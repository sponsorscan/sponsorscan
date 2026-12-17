#!/bin/sh
# The `sponsorscan` command of an installed copy, copied into bin/ by install.sh.
#
# It runs sponsorscan from the install folder, so the database, profiles and
# reports live there whichever folder it is started from. Once a day it lets
# the updater prepare a newer release in app.next/, which it swaps in here,
# after Python has exited. After each swap it refreshes both bin/updater.py and
# this launcher from app/ so fixes to the launcher reach installed users.
SPONSORSCAN_CALLER_CWD="$(pwd -P)"
export SPONSORSCAN_CALLER_CWD
SPONSORSCAN_HOME="$(cd "$(dirname "$0")/.." && pwd -P)" || exit 1
export SPONSORSCAN_HOME
export UV_PYTHON_INSTALL_DIR="$SPONSORSCAN_HOME/python" UV_CACHE_DIR="$SPONSORSCAN_HOME/cache"
cd "$SPONSORSCAN_HOME" || exit 1
PY="$SPONSORSCAN_HOME/.venv/bin/python"
UPDATER="$SPONSORSCAN_HOME/bin/updater.py"

short() {
  ver="$(cat "$1/.sponsorscan-commit" 2>/dev/null)"
  case "$ver" in
    v*) printf '%s' "$ver" ;;
    *) printf '%s' "$ver" | cut -c1-7 ;;
  esac
}

# app.next/ counts only once updater.py has written its version file, last.
# Keeps app.previous intact until both moves succeed.
swap() {
  strict="${1:-0}"
  [ -f app.next/.sponsorscan-commit ] || return 0
  rm -rf app.staging_old
  if ! mv app app.staging_old 2>/dev/null; then
    [ "$strict" = "1" ] && echo "Could not swap in the update (close any running sponsorscan process and retry)." >&2
    return "$strict"
  fi
  if mv app.next app 2>/dev/null; then
    rm -rf app.previous
    mv app.staging_old app.previous 2>/dev/null || true
    "$PY" "$UPDATER" refresh-bin 2>/dev/null || {
      [ ! -f app/updater.py ] || cp app/updater.py "$UPDATER"
    }
    echo "Updated sponsorscan to $(short app)."
    return 0
  else
    mv app.staging_old app 2>/dev/null || true
    [ "$strict" = "1" ] && echo "Could not activate the new version; previous version kept." >&2
    return "$strict"
  fi
}

case "${1:-}" in
  update)
    if [ "${2:-}" = "--undo" ]; then
      [ -d app.previous ] || { echo "There is no earlier version to go back to." >&2; exit 1; }
      [ -f app/.sponsorscan-commit ] && "$PY" "$UPDATER" skip "$(cat app/.sponsorscan-commit)"
      rm -rf app.undone
      if mv app app.undone && mv app.previous app; then
        rm -rf app.undone
        "$PY" "$UPDATER" refresh-bin 2>/dev/null || true
      else
        [ -d app ] || [ ! -d app.undone ] || mv app.undone app
        echo "Could not switch back to the earlier version." >&2
        exit 1
      fi
      echo "Back on $(short app). sponsorscan skips the version you undid and updates again when a newer one lands."
      exit 0
    fi
    "$PY" "$UPDATER" check --force || exit 1
    swap 1 || exit 1
    exit 0
    ;;
  uninstall)
    printf 'Remove sponsorscan from %s? [y/N] ' "$SPONSORSCAN_HOME"
    read -r answer
    case "$answer" in [yY]*) ;; *) echo "Nothing was removed."; exit 0 ;; esac
    printf 'Delete your data too (database, profiles, reports)? [y/N] '
    read -r wipe
    case "$wipe" in
      [yY]*) ;;
      *) "$PY" "$UPDATER" keep-data "$HOME/sponsorscan-data" || exit 1 ;;
    esac
    for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
      if [ -f "$rc" ] && grep -qi '# added by sponsorscan' "$rc"; then
        # cat into the file, not mv, so a symlinked dotfile stays a symlink.
        # grep -v exits 1 when the file held only sponsorscan's line, so ignore its status.
        grep -vi '# added by sponsorscan' "$rc" > "$rc.sponsorscan" || true
        cat "$rc.sponsorscan" > "$rc"
        rm -f "$rc.sponsorscan"
      fi
    done
    rm -f "$HOME/.config/fish/conf.d/sponsorscan.fish"
    cd "$HOME" && rm -rf "$SPONSORSCAN_HOME"
    echo "sponsorscan is uninstalled. Open a new terminal to drop it from PATH."
    exit 0
    ;;
esac

[ -n "${SPONSORSCAN_NO_UPDATE:-}" ] || "$PY" "$UPDATER" check 2>/dev/null
swap 0
exec "$PY" app/sponsorscan.py "$@"
