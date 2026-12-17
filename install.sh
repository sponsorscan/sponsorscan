#!/bin/sh
# Installs sponsorscan for this user, with nothing to set up first:
#
#     curl -LsSf https://sponsorscan.org/install.sh | sh
#
# Everything goes into one folder: uv (Astral's Python installer) at a pinned
# version, the latest verified release (or main until the first tagged release
# with SHA256SUMS is published), Python 3.12 and the dependencies.
# It adds a `sponsorscan` command to PATH and opens the dashboard. On a copy that
# is already installed, it updates it instead. docs/REFERENCE.md#installed-copy
# describes the result.
#
# Environment variables:
#
# SPONSORSCAN_HOME      Where to install. Default: ~/.sponsorscan
# SPONSORSCAN_SOURCE    A local checkout to install instead of downloading (CI)
# SPONSORSCAN_NO_START  Set to 1 to finish without opening the dashboard
set -eu

UV_VERSION="0.13.8"
REPO="sponsorscan/sponsorscan"
HOME_DIR="${SPONSORSCAN_HOME:-$HOME/.sponsorscan}"
mkdir -p "$HOME_DIR"
HOME_DIR="$(cd "$HOME_DIR" && pwd -P)"
BIN="$HOME_DIR/bin"
export UV_PYTHON_INSTALL_DIR="$HOME_DIR/python" UV_CACHE_DIR="$HOME_DIR/cache"
export UV_PYTHON_PREFERENCE=only-managed

say() { printf '%s\n' "$*"; }
fail() {
  printf '\nsponsorscan could not be installed: %s\n' "$*" >&2
  exit 1
}
need() { command -v "$1" >/dev/null 2>&1 || fail "it needs \`$1\`. Install it with your package manager and run this again."; }

sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    fail "it needs \`sha256sum\` or \`shasum\` to verify the release checksum."
  fi
}

need curl
need tar

# Only delegate to `update` when the existing installation is intact; otherwise repair it.
if [ -f "$HOME_DIR/app/.sponsorscan-commit" ] \
    && [ -x "$BIN/sponsorscan" ] \
    && [ -x "$BIN/uv" ] \
    && [ -x "$HOME_DIR/.venv/bin/python" ] \
    && [ -z "${SPONSORSCAN_SOURCE:-}" ]; then
  say "sponsorscan is already installed in $HOME_DIR, so this updates it."
  exec "$BIN/sponsorscan" update
fi

mkdir -p "$BIN"
# Inside the install folder, so the final move never crosses file systems.
TMP="$(mktemp -d "$HOME_DIR/.install-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

say "Installing sponsorscan into $HOME_DIR"

say "  1/4  uv $UV_VERSION"
# Download to a file first so curl failures are never masked by POSIX sh lacking pipefail.
curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" -o "$TMP/uv-install.sh" \
  || fail "uv could not be downloaded from astral.sh. If your network blocks it, install from source: https://github.com/$REPO#install-from-source"
env UV_UNMANAGED_INSTALL="$BIN" sh "$TMP/uv-install.sh" >/dev/null \
  || fail "uv could not be installed."
[ -x "$BIN/uv" ] || fail "uv did not install into $BIN."

say "  2/4  sponsorscan's code"
if [ -n "${SPONSORSCAN_SOURCE:-}" ]; then
  mkdir "$TMP/app"
  # Both spellings of each pattern: GNU tar and macOS's bsdtar match them differently.
  (cd "$SPONSORSCAN_SOURCE" && tar -cf - --exclude=./.git --exclude=.git --exclude=./.venv \
      --exclude=.venv --exclude='*.db' .) \
    | (cd "$TMP/app" && tar -xf -) || fail "$SPONSORSCAN_SOURCE could not be copied."
  printf 'local\n' > "$TMP/app/.sponsorscan-commit"
else
  # Prefer the newest verified tagged release (vX.Y.Z with SHA256SUMS); fall back to main
  # only if no verified release exists on GitHub yet.
  VERSION=""
  TARBALL="$TMP/code.tar.gz"
  if curl -fsSL -H 'Accept: application/vnd.github+json' "https://api.github.com/repos/$REPO/releases?per_page=20" -o "$TMP/releases.json" 2>/dev/null; then
    REL_TAG="$(grep -o '"tag_name"[[:space:]]*:[[:space:]]*"v[0-9][0-9]*\.[0-9][0-9]*\.[0-9][^"]*"' "$TMP/releases.json" | head -n 1 | sed 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/' || true)"
    if [ -n "$REL_TAG" ] && grep -q "\"name\"[[:space:]]*:[[:space:]]*\"SHA256SUMS\"" "$TMP/releases.json" \
        && grep -q "\"name\"[[:space:]]*:[[:space:]]*\"sponsorscan-$REL_TAG.tar.gz\"" "$TMP/releases.json"; then
      curl -fsSL "https://github.com/$REPO/releases/download/$REL_TAG/SHA256SUMS" -o "$TMP/SHA256SUMS" \
        || fail "could not download SHA256SUMS for $REL_TAG."
      curl -fsSL "https://github.com/$REPO/releases/download/$REL_TAG/sponsorscan-$REL_TAG.tar.gz" -o "$TARBALL" \
        || fail "could not download sponsorscan $REL_TAG from GitHub."
      EXPECTED="$(awk -v f="sponsorscan-$REL_TAG.tar.gz" '$2 == f || $2 == "*"f {print tolower($1); exit}' "$TMP/SHA256SUMS")"
      [ -n "$EXPECTED" ] || fail "SHA256SUMS did not list sponsorscan-$REL_TAG.tar.gz."
      ACTUAL="$(sha256_file "$TARBALL" | tr 'A-F' 'a-f')"
      [ "$ACTUAL" = "$EXPECTED" ] || fail "SHA-256 verification failed for $REL_TAG."
      VERSION="$REL_TAG"
    fi
  fi
  if [ -z "$VERSION" ]; then
    SHA="$(curl -fsSL -H 'Accept: application/vnd.github.sha' "https://api.github.com/repos/$REPO/commits/main")" \
      || fail "GitHub did not answer. Check your connection and run this again."
    case "$SHA" in
      *[!0-9a-f]*|"") fail "GitHub returned an unexpected commit hash." ;;
    esac
    [ "${#SHA}" -eq 40 ] || fail "GitHub returned an unexpected commit hash."
    curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$SHA" -o "$TARBALL" \
      || fail "the code could not be downloaded from GitHub. Check your connection and run this again."
    VERSION="$SHA"
  fi
  mkdir "$TMP/unpacked"
  tar -xzf "$TARBALL" -C "$TMP/unpacked" || fail "the downloaded archive could not be unpacked."
  TOP="$(find "$TMP/unpacked" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  [ -n "$TOP" ] && [ -d "$TOP" ] || fail "the downloaded archive did not contain an app folder."
  mv "$TOP" "$TMP/app"
  printf '%s\n' "$VERSION" > "$TMP/app/.sponsorscan-commit"
fi

say "  3/4  Python 3.12 and the dependencies"
"$BIN/uv" python install 3.12 -q || fail "uv could not install Python 3.12."
"$BIN/uv" venv -q --python 3.12 "$TMP/.venv" || fail "the Python environment could not be created."
"$BIN/uv" pip install -q --python "$TMP/.venv/bin/python" -r "$TMP/app/requirements.txt" \
  || fail "the dependencies could not be installed. Check your connection and run this again."
rm -rf "$HOME_DIR/.venv"
mv "$TMP/.venv" "$HOME_DIR/.venv"
rm -rf "$HOME_DIR/app"
mv "$TMP/app" "$HOME_DIR/app"

say "  4/4  The sponsorscan command"
tr -d '\r' < "$HOME_DIR/app/installer/sponsorscan.sh" > "$BIN/sponsorscan"
chmod +x "$BIN/sponsorscan"
cp "$HOME_DIR/app/updater.py" "$BIN/updater.py"
printf '{"last_check": %s}\n' "$(date +%s)" > "$HOME_DIR/.sponsorscan-install.json"

# Escape double-quote special chars for POSIX shell and single quotes for Fish.
BIN_SH="$(printf '%s' "$BIN" | sed 's/[\\"$`]/\\&/g')"
LINE="export PATH=\"$BIN_SH:\$PATH\"  # added by sponsorscan"
UPDATED_RC=0
for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
  if [ -f "$rc" ] || { [ "$rc" = "$HOME/.zshrc" ] && [ "$(basename "${SHELL:-}")" = zsh ]; }; then
    if grep -qi '# added by sponsorscan' "$rc" 2>/dev/null; then
      grep -vi '# added by sponsorscan' "$rc" > "$rc.sponsorscan" || true
      printf '%s\n' "$LINE" >> "$rc.sponsorscan"
      cat "$rc.sponsorscan" > "$rc"
      rm -f "$rc.sponsorscan"
    else
      printf '\n%s\n' "$LINE" >> "$rc"
    fi
    UPDATED_RC=1
  fi
done
if [ "$UPDATED_RC" -eq 0 ]; then
  printf '\n%s\n' "$LINE" >> "$HOME/.profile"
fi
if [ -d "$HOME/.config/fish" ]; then
  mkdir -p "$HOME/.config/fish/conf.d"
  BIN_FISH="$(printf '%s' "$BIN" | sed "s/'/\\\\'/g")"
  printf "fish_add_path '%s'  # added by sponsorscan\n" "$BIN_FISH" > "$HOME/.config/fish/conf.d/sponsorscan.fish"
fi

rm -rf "$TMP"
trap - EXIT
say ""
say "sponsorscan is installed in $HOME_DIR"
say "  Open it from a new terminal:          sponsorscan dashboard"
say "  It updates itself once a day. Undo:   sponsorscan update --undo"
say "  Something not working?               sponsorscan doctor"
[ -z "${SPONSORSCAN_NO_START:-}" ] || exit 0
say ""
say "Opening the dashboard. Press Ctrl+C to stop it."
exec "$BIN/sponsorscan" dashboard
