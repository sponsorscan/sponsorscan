#!/bin/sh
# Installs SponsorScan for this user, with nothing to set up first:
#
#     curl -LsSf https://sponsorscan.pages.dev/install.sh | sh
#
# Everything goes into one folder: uv (Astral's Python installer) at a pinned
# version, the code of main's latest commit, Python 3.12 and the dependencies.
# It adds a `sponsorscan` command to PATH and opens the dashboard. On a copy that
# is already installed, it updates it instead. docs/REFERENCE.md#installed-copy
# describes the result.
#
# Environment variables:
#
# SPONSORSCAN_HOME      Where to install. Default: ~/.sponsorscan
# SPONSORSCAN_SOURCE    A local checkout to install instead of downloading main (CI)
# SPONSORSCAN_NO_START  Set to 1 to finish without opening the dashboard
set -eu

UV_VERSION="0.13.8"
REPO="sponsorscan/sponsorscan"
HOME_DIR="${SPONSORSCAN_HOME:-$HOME/.sponsorscan}"
BIN="$HOME_DIR/bin"
export UV_PYTHON_INSTALL_DIR="$HOME_DIR/python" UV_CACHE_DIR="$HOME_DIR/cache"
export UV_PYTHON_PREFERENCE=only-managed

say() { printf '%s\n' "$*"; }
fail() {
  printf '\nSponsorScan could not be installed: %s\n' "$*" >&2
  exit 1
}
need() { command -v "$1" >/dev/null 2>&1 || fail "it needs \`$1\`. Install it with your package manager and run this again."; }

need curl
need tar

if [ -f "$HOME_DIR/app/.sponsorscan-commit" ] && [ -z "${SPONSORSCAN_SOURCE:-}" ]; then
  say "SponsorScan is already installed in $HOME_DIR, so this updates it."
  exec "$BIN/sponsorscan" update
fi

mkdir -p "$BIN"
# Inside the install folder, so the final move never crosses file systems.
TMP="$(mktemp -d "$HOME_DIR/.install-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

say "Installing SponsorScan into $HOME_DIR"

say "  1/4  uv $UV_VERSION"
curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" | env UV_UNMANAGED_INSTALL="$BIN" sh >/dev/null \
  || fail "uv could not be downloaded from astral.sh. If your network blocks it, install from source: https://github.com/$REPO#install-from-source"

say "  2/4  SponsorScan's code"
if [ -n "${SPONSORSCAN_SOURCE:-}" ]; then
  mkdir "$TMP/app"
  # Both spellings of each pattern: GNU tar and macOS's bsdtar match them differently.
  (cd "$SPONSORSCAN_SOURCE" && tar -cf - --exclude=./.git --exclude=.git --exclude=./.venv \
      --exclude=.venv --exclude='*.db' .) \
    | (cd "$TMP/app" && tar -xf -) || fail "$SPONSORSCAN_SOURCE could not be copied."
  printf 'local\n' > "$TMP/app/.sponsorscan-commit"
else
  SHA="$(curl -fsSL -H 'Accept: application/vnd.github.sha' "https://api.github.com/repos/$REPO/commits/main")" \
    || fail "GitHub did not answer. Check your connection and run this again."
  curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$SHA" | tar -xzf - -C "$TMP" \
    || fail "the code could not be downloaded from GitHub. Check your connection and run this again."
  mv "$TMP/sponsorscan-$SHA" "$TMP/app"
  printf '%s\n' "$SHA" > "$TMP/app/.sponsorscan-commit"
fi

say "  3/4  Python 3.12 and the dependencies"
"$BIN/uv" python install 3.12 -q || fail "uv could not install Python 3.12."
rm -rf "$HOME_DIR/.venv"
"$BIN/uv" venv -q --python 3.12 "$HOME_DIR/.venv" || fail "the Python environment could not be created."
"$BIN/uv" pip install -q --python "$HOME_DIR/.venv/bin/python" -r "$TMP/app/requirements.txt" \
  || fail "the dependencies could not be installed. Check your connection and run this again."
rm -rf "$HOME_DIR/app"
mv "$TMP/app" "$HOME_DIR/app"

say "  4/4  The sponsorscan command"
tr -d '\r' < "$HOME_DIR/app/installer/sponsorscan.sh" > "$BIN/sponsorscan"
chmod +x "$BIN/sponsorscan"
cp "$HOME_DIR/app/updater.py" "$BIN/updater.py"
printf '{"last_check": %s}\n' "$(date +%s)" > "$HOME_DIR/.sponsorscan-install.json"

LINE="export PATH=\"$BIN:\$PATH\"  # added by SponsorScan"
for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
  if [ -f "$rc" ] || { [ "$rc" = "$HOME/.zshrc" ] && [ "$(basename "${SHELL:-}")" = zsh ]; }; then
    grep -q '# added by SponsorScan' "$rc" 2>/dev/null || printf '\n%s\n' "$LINE" >> "$rc"
  fi
done
if [ -d "$HOME/.config/fish" ]; then
  mkdir -p "$HOME/.config/fish/conf.d"
  printf 'fish_add_path %s  # added by SponsorScan\n' "$BIN" > "$HOME/.config/fish/conf.d/sponsorscan.fish"
fi

rm -rf "$TMP"
trap - EXIT
say ""
say "SponsorScan is installed in $HOME_DIR"
say "  Open it from a new terminal:          sponsorscan dashboard"
say "  It updates itself once a day. Undo:   sponsorscan update --undo"
say "  Something not working?               sponsorscan doctor"
[ -z "${SPONSORSCAN_NO_START:-}" ] || exit 0
say ""
say "Opening the dashboard. Press Ctrl+C to stop it."
exec "$BIN/sponsorscan" dashboard
