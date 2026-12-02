#!/bin/sh
# The `sponsorscan` command of an installed copy, copied into bin/ by install.sh.
#
# It runs sponsorscan from the install folder, so the database, profiles and
# reports live there whichever folder it is started from. Once a day it lets
# the updater prepare a newer commit of main in app.next/, which it swaps in
# here, after Python has exited. The updater runs from its own copy in bin/,
# refreshed after each update, so a version without a working updater can never
# stop the next one. docs/REFERENCE.md#installed-copy has the details.
SPONSORSCAN_HOME="$(cd "$(dirname "$0")/.." && pwd -P)" || exit 1
export SPONSORSCAN_HOME
export UV_PYTHON_INSTALL_DIR="$SPONSORSCAN_HOME/python" UV_CACHE_DIR="$SPONSORSCAN_HOME/cache"
cd "$SPONSORSCAN_HOME" || exit 1
PY="$SPONSORSCAN_HOME/.venv/bin/python"
UPDATER="$SPONSORSCAN_HOME/bin/updater.py"

short() { cut -c1-7 "$1/.sponsorscan-commit" 2>/dev/null; }

# app.next/ counts only once updater.py has written its commit file, last.
swap() {
  [ -f app.next/.sponsorscan-commit ] || return 0
  rm -rf app.previous
  mv app app.previous || return 0
  if mv app.next app; then
    [ ! -f app/updater.py ] || cp app/updater.py "$UPDATER"
    echo "Updated sponsorscan to $(short app)."
  else
    mv app.previous app
  fi
}

case "${1:-}" in
  update)
    if [ "${2:-}" = "--undo" ]; then
      [ -d app.previous ] || { echo "There is no earlier version to go back to." >&2; exit 1; }
      "$PY" "$UPDATER" skip "$(cat app/.sponsorscan-commit)"
      rm -rf app.undone
      { mv app app.undone && mv app.previous app && rm -rf app.undone; } || exit 1
      echo "Back on $(short app). sponsorscan skips the version you undid and updates again when a newer one lands."
      exit 0
    fi
    "$PY" "$UPDATER" check --force || exit 1
    swap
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
        grep -vi '# added by sponsorscan' "$rc" > "$rc.sponsorscan" && cat "$rc.sponsorscan" > "$rc"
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
swap
exec "$PY" app/sponsorscan.py "$@"
