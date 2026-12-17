"""Keep an installed copy of sponsorscan current with verified releases.

install.sh and install.ps1 install sponsorscan into one folder
(docs/REFERENCE.md#installed-copy):

    bin/            the `sponsorscan` command, uv, and a copy of this file
    app/            the installed code, named in app/.sponsorscan-commit
    app.next/       a newer release, prepared here and swapped in by the command
    app.previous/   the code before the last swap, for `sponsorscan update --undo`
    .venv/          the dependencies, shared by every version

When a tagged GitHub Release (`vX.Y.Z`) with a `SHA256SUMS` manifest exists,
updates fetch that release tarball and verify its SHA-256 before unpacking.
Until the first verified release is published, `commits/main` is used as a
fallback.

This module only prepares app.next/. The `sponsorscan` command renames the
folders after Python has exited, because Windows will not rename a folder whose
files are open. It never touches the user's data, and a failure at any step
leaves the installed copy as it was.

    python bin/updater.py check [--force]   prepare app.next/ when a new release lands
    python bin/updater.py skip VERSION      stop updating to VERSION (after --undo)
    python bin/updater.py refresh-bin       refresh bin/updater.py and the launcher from app/
    python bin/updater.py keep-data DEST    move the user's files out (uninstall)

Environment variables:

SPONSORSCAN_HOME
    The install folder. Set by the command; defaults to the folder above bin/.

GITHUB_TOKEN
    Optional. Sent with GitHub API requests; CI sets it to stay under the
    unauthenticated rate limit.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

REPO = "sponsorscan/sponsorscan"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
LATEST_URL = f"https://api.github.com/repos/{REPO}/commits/main"
TARBALL_URL = f"https://codeload.github.com/{REPO}/tar.gz/{{sha}}"
RELEASE_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CHECK_EVERY = 24 * 3600
LOOKUP_TIMEOUT = 5  # seconds; a slow network must not hold up every command
DOWNLOAD_TIMEOUT = 120
MAX_API_BYTES = 1 * 1024 * 1024
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
LOCK_STALE_SECONDS = 15 * 60
STATE = ".sponsorscan-install.json"
LOCK = ".sponsorscan-update.lock"
COMMIT = ".sponsorscan-commit"
# What the installer and updater own. Everything else in the folder is the user's.
INSTALL_PARTS = {"bin", "python", "cache", ".venv", "app", "app.next", "app.previous",
                 "app.undone", "app.staging_old", STATE, LOCK}
# The alert passwords `sponsorscan secrets` saves (alert_settings.py). The user's,
# but not kept on uninstall: they go with the folder rather than outlive the app.
SECRETS = "secrets.env"


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse redirects that downgrade from HTTPS to plain HTTP or another scheme."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme.lower() != "https":
            raise urllib.error.URLError(f"refused non-HTTPS redirect to {newurl!r}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTPS_OPENER = urllib.request.build_opener(_HttpsOnlyRedirectHandler)


def _https_get(url: str, headers: dict[str, str], timeout: int, max_bytes: int) -> bytes:
    if urlsplit(url).scheme.lower() != "https":
        raise ValueError(f"refused non-HTTPS URL: {url!r}")
    request = urllib.request.Request(url, headers=headers)
    with _HTTPS_OPENER.open(request, timeout=timeout) as response:
        buf = bytearray()
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > max_bytes:
                raise ValueError(f"response from {url} exceeded {max_bytes} bytes")
        return bytes(buf)


def load_state(home: Path) -> dict:
    try:
        data = json.loads((home / STATE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(home: Path, state: dict) -> None:
    target = home / STATE
    tmp = home / f"{STATE}.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def installed_commit(home: Path) -> str:
    try:
        return (home / "app" / COMMIT).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def due(state: dict, now: float) -> bool:
    last = state.get("last_check")
    if last is None:
        return True
    try:
        return now - float(last) >= CHECK_EVERY
    except (TypeError, ValueError):
        return True


def _api_headers(accept: str) -> dict[str, str]:
    headers = {"Accept": accept, "User-Agent": "sponsorscan-updater"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def latest_release() -> dict | None:
    """Newest tagged GitHub Release (`vX.Y.Z`) carrying a tarball and SHA256SUMS."""
    raw = _https_get(RELEASES_URL, _api_headers("application/vnd.github+json"),
                     LOOKUP_TIMEOUT, MAX_API_BYTES)
    releases = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(releases, list):
        return None
    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
            continue
        tag = str(rel.get("tag_name") or "").strip()
        if not RELEASE_TAG_RE.fullmatch(tag):
            continue
        assets = {
            a.get("name"): a.get("browser_download_url")
            for a in (rel.get("assets") or [])
            if isinstance(a, dict) and a.get("name") and a.get("browser_download_url")
        }
        tarball_name = f"sponsorscan-{tag}.tar.gz"
        if tarball_name in assets and "SHA256SUMS" in assets:
            return {
                "version": tag,
                "tarball_name": tarball_name,
                "tarball_url": assets[tarball_name],
                "checksums_url": assets["SHA256SUMS"],
            }
    return None


def verify_sha256(archive: bytes, checksums_text: str, filename: str) -> None:
    """Verify `archive` against `filename`'s entry in a SHA256SUMS manifest."""
    expected = None
    for line in checksums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].lower()
            name = parts[-1].lstrip("*")
            if name == filename and SHA256_RE.fullmatch(digest):
                expected = digest
                break
    if not expected:
        raise ValueError(f"SHA256SUMS does not contain a checksum for {filename}")
    actual = hashlib.sha256(archive).hexdigest()
    if actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {filename}: expected {expected[:12]}..., got {actual[:12]}..."
        )


def download_release(release: dict) -> bytes:
    """Download a tagged release tarball and verify its SHA-256 against SHA256SUMS."""
    headers = {"User-Agent": "sponsorscan-updater"}
    checksums = _https_get(release["checksums_url"], headers, LOOKUP_TIMEOUT, MAX_API_BYTES)
    archive = _https_get(release["tarball_url"], headers, DOWNLOAD_TIMEOUT, MAX_ARCHIVE_BYTES)
    verify_sha256(archive, checksums.decode("utf-8", "replace"), release["tarball_name"])
    return archive


def latest_commit() -> str:
    """main's latest commit. Used only until the first verified release is published."""
    raw = _https_get(LATEST_URL, _api_headers("application/vnd.github.sha"),
                     LOOKUP_TIMEOUT, MAX_API_BYTES)
    sha = raw.decode("ascii", "replace").strip()
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError(f"GitHub answered something other than a commit: {sha[:60]!r}")
    return sha


def download(sha: str) -> bytes:
    return _https_get(
        TARBALL_URL.format(sha=sha),
        {"User-Agent": "sponsorscan-updater"},
        DOWNLOAD_TIMEOUT,
        MAX_ARCHIVE_BYTES,
    )


def unpack(archive: bytes, dest: Path) -> None:
    """Unpack a GitHub tarball into dest, dropping its one top-level folder."""
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp).resolve()
        # The "data" filter refuses paths that leave the folder, links that point
        # outside it, and device files. An installed copy runs Python 3.12, which
        # has it, as does every Python this repository supports from 3.10.12.
        if not hasattr(tarfile, "data_filter"):
            raise ValueError("this Python cannot unpack archives safely; it needs 3.10.12 or newer")
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            tar.extractall(root, filter="data")
        tops = list(root.iterdir())
        if len(tops) != 1 or not tops[0].is_dir():
            raise ValueError("the archive does not hold exactly one folder")
        shutil.move(str(tops[0]), str(dest))


def install_requirements(home: Path, requirements: Path) -> None:
    uv = home / "bin" / ("uv.exe" if os.name == "nt" else "uv")
    python = home / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = dict(os.environ, UV_CACHE_DIR=str(home / "cache"),
               UV_PYTHON_INSTALL_DIR=str(home / "python"))
    subprocess.run([str(uv), "pip", "install", "--quiet", "--python", str(python),
                    "-r", str(requirements)], check=True, env=env)


def _requirements(folder: Path) -> str:
    try:
        return (folder / "requirements.txt").read_text(encoding="utf-8")
    except OSError:
        return ""


@contextmanager
def _update_lock(home: Path):
    """Best-effort exclusive lock so concurrent invocations never race on app.next."""
    lock_path = home / LOCK
    acquired = False
    for _ in range(2):
        try:
            fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
            acquired = True
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > LOCK_STALE_SECONDS:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            break
        except OSError:
            break
    try:
        yield acquired
    finally:
        if acquired:
            lock_path.unlink(missing_ok=True)


def check(home: Path, force: bool = False, now: float | None = None, fetch=None,
          fetch_archive=None, install=None, fetch_release=None):
    """Prepare app.next/ when a newer release lands. Returns (status, version).

    fetch, fetch_archive, fetch_release and install default to GitHub and uv;
    tests pass stand-ins. They are looked up at call time so patched module
    attributes take effect.
    """
    use_default_release = fetch is None and fetch_archive is None
    fetch = fetch or latest_commit
    fetch_archive = fetch_archive or download
    fetch_release = fetch_release or latest_release
    install = install or install_requirements
    now = time.time() if now is None else now
    state = load_state(home)
    if not force and not due(state, now):
        return "not due", None

    with _update_lock(home) as locked:
        if not locked:
            return "not due", None
        nxt = home / "app.next"
        try:
            # Recorded before the lookup, so an offline machine waits a day
            # instead of paying the timeout on every command.
            state["last_check"] = now
            save_state(home, state)

            release = fetch_release() if use_default_release else None
            version = release["version"] if release else fetch()
            if version == installed_commit(home):
                shutil.rmtree(nxt, ignore_errors=True)
                return "up to date", version
            if version == state.get("skip"):
                shutil.rmtree(nxt, ignore_errors=True)
                return "skipped", version
            marker = nxt / COMMIT
            if marker.is_file() and marker.read_text(encoding="utf-8").strip() == version:
                return "prepared", version  # prepared earlier, still waiting for the swap
            if nxt.exists():
                shutil.rmtree(nxt)
            archive = download_release(release) if release else fetch_archive(version)
            unpack(archive, nxt)
            if _requirements(home / "app") != _requirements(nxt):
                install(home, nxt / "requirements.txt")
            # Written last: the command swaps only a folder that has it.
            marker.write_text(version + "\n", encoding="utf-8")
            return "prepared", version
        except Exception as exc:  # any failure leaves the installed copy as it was
            shutil.rmtree(nxt, ignore_errors=True)
            if force:
                print(f"sponsorscan could not update: {exc}. Check your connection and run "
                      "`sponsorscan update` again.", file=sys.stderr)
            return "failed", None


def skip(home: Path, version: str) -> None:
    state = load_state(home)
    state["skip"] = version
    save_state(home, state)
    shutil.rmtree(home / "app.next", ignore_errors=True)


def refresh_bin(home: Path) -> None:
    """Refresh bin/updater.py and the installed launcher script from app/."""
    app = home / "app"
    bin_dir = home / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    updater_src = app / "updater.py"
    if updater_src.is_file():
        tmp = bin_dir / "updater.py.new"
        shutil.copy2(updater_src, tmp)
        os.replace(tmp, bin_dir / "updater.py")

    if os.name == "nt":
        launcher_src = app / "installer" / "sponsorscan.cmd"
        if launcher_src.is_file():
            text = launcher_src.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
            tmp = bin_dir / "sponsorscan.cmd.new"
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, bin_dir / "sponsorscan.cmd")
    else:
        launcher_src = app / "installer" / "sponsorscan.sh"
        if launcher_src.is_file():
            text = launcher_src.read_text(encoding="utf-8").replace("\r\n", "\n")
            tmp = bin_dir / "sponsorscan.new"
            tmp.write_text(text, encoding="utf-8")
            os.chmod(tmp, 0o755)
            os.replace(tmp, bin_dir / "sponsorscan")


def keep_data(home: Path, dest: Path) -> Path:
    """Move the user's files out of the install folder; returns where they went."""
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        dest = dest.with_name(f"{dest.name}-{time.strftime('%Y%m%d-%H%M%S')}")
    for item in sorted(home.iterdir()):
        if (item.name in INSTALL_PARTS or item.name.startswith(".install-")
                or item.name.startswith(STATE + ".")
                or item.name in (SECRETS, SECRETS + ".tmp")):
            continue
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(item), str(dest / item.name))
    return dest


def _short(version: str) -> str:
    return version if RELEASE_TAG_RE.fullmatch(version or "") else (version or "")[:7]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Keep an installed sponsorscan current.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check_cmd = sub.add_parser("check", help="Prepare app.next/ when a new release lands")
    check_cmd.add_argument("--force", action="store_true", help="Check now, not once a day")
    skip_cmd = sub.add_parser("skip", help="Stop updating to this version")
    skip_cmd.add_argument("sha")
    sub.add_parser("refresh-bin", help="Refresh bin/updater.py and the launcher from app/")
    keep_cmd = sub.add_parser("keep-data", help="Move the user's files out before uninstalling")
    keep_cmd.add_argument("dest")
    args = parser.parse_args(argv)
    home = Path(os.environ.get("SPONSORSCAN_HOME") or Path(__file__).resolve().parent.parent)

    if args.cmd == "skip":
        skip(home, args.sha)
        return 0
    if args.cmd == "refresh-bin":
        refresh_bin(home)
        return 0
    if args.cmd == "keep-data":
        dest = keep_data(home, Path(args.dest).expanduser())
        if dest.exists():
            print(f"Your data is in {dest}")
            if any(dest.glob("service-account*.json")):
                print("Note: your Google service-account key file was moved there too; "
                      "delete it if you no longer need it.")
        else:
            print("No personal data files were found to move.")
        return 0
    status, sha = check(home, force=args.force)
    if args.force and status == "up to date":
        print(f"sponsorscan is up to date ({_short(sha)}).")
    elif args.force and status == "skipped":
        print(f"Latest version is still {_short(sha)}, the version you undid. sponsorscan will "
              "update when a newer one lands.")
    return 1 if args.force and status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
