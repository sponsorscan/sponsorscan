"""Keep an installed copy of sponsorscan current with main.

install.sh and install.ps1 install sponsorscan into one folder
(docs/REFERENCE.md#installed-copy):

    bin/            the `sponsorscan` command, uv, and a copy of this file
    app/            the code of one commit of main, named in app/.sponsorscan-commit
    app.next/       a newer commit, prepared here and swapped in by the command
    app.previous/   the code before the last swap, for `sponsorscan update --undo`
    .venv/          the dependencies, shared by every version

This module only prepares app.next/. The `sponsorscan` command renames the
folders after Python has exited, because Windows will not rename a folder whose
files are open. It never touches the user's data, and a failure at any step
leaves the installed copy as it was.

The command runs the copy in bin/, which it refreshes from app/ after each
update, so a version that lacks a working updater can never stop the next one:

    python bin/updater.py check [--force]   prepare app.next/ if main has moved on
    python bin/updater.py skip SHA          stop updating to SHA (after --undo)
    python bin/updater.py keep-data DEST    move the user's files out (uninstall)

Environment variables:

SPONSORSCAN_HOME
    The install folder. Set by the command; defaults to the folder above bin/.

GITHUB_TOKEN
    Optional. Sent with the GitHub API request; CI sets it to stay under the
    unauthenticated rate limit.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = "sponsorscan/sponsorscan"
LATEST_URL = f"https://api.github.com/repos/{REPO}/commits/main"
TARBALL_URL = f"https://codeload.github.com/{REPO}/tar.gz/{{sha}}"
CHECK_EVERY = 24 * 3600
LOOKUP_TIMEOUT = 5  # seconds; a slow network must not hold up every command
DOWNLOAD_TIMEOUT = 120
STATE = ".sponsorscan-install.json"
COMMIT = ".sponsorscan-commit"
# What the installer and updater own. Everything else in the folder is the user's.
INSTALL_PARTS = {"bin", "python", "cache", ".venv", "app", "app.next", "app.previous",
                 "app.undone", STATE}
# The alert passwords `sponsorscan secrets` saves (alert_settings.py). The user's,
# but not kept on uninstall: they go with the folder rather than outlive the app.
SECRETS = "secrets.env"


def load_state(home: Path) -> dict:
    try:
        return json.loads((home / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(home: Path, state: dict) -> None:
    (home / STATE).write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def installed_commit(home: Path) -> str:
    try:
        return (home / "app" / COMMIT).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def due(state: dict, now: float) -> bool:
    last = state.get("last_check")
    return last is None or now - float(last) >= CHECK_EVERY


def latest_commit() -> str:
    """main's latest commit. The sha media type answers with the bare hash."""
    request = urllib.request.Request(LATEST_URL, headers={
        "Accept": "application/vnd.github.sha", "User-Agent": "sponsorscan-updater"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=LOOKUP_TIMEOUT) as response:
        sha = response.read().decode("ascii", "replace").strip()
    if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError(f"GitHub answered something other than a commit: {sha[:60]!r}")
    return sha


def download(sha: str) -> bytes:
    request = urllib.request.Request(TARBALL_URL.format(sha=sha),
                                     headers={"User-Agent": "sponsorscan-updater"})
    with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
        return response.read()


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


def check(home: Path, force: bool = False, now: float | None = None, fetch=None,
          fetch_archive=None, install=None):
    """Prepare app.next/ when main has moved on. Returns (status, commit).

    fetch, fetch_archive and install default to the network and uv; tests pass
    stand-ins. They are looked up at call time so a patched module attribute
    takes effect.
    """
    fetch = fetch or latest_commit
    fetch_archive = fetch_archive or download
    install = install or install_requirements
    now = time.time() if now is None else now
    state = load_state(home)
    if not force and not due(state, now):
        return "not due", None
    # Recorded before the lookup, so an offline machine waits a day instead of
    # paying the timeout on every command.
    state["last_check"] = now
    save_state(home, state)
    nxt = home / "app.next"
    try:
        sha = fetch()
        if sha == installed_commit(home):
            return "up to date", sha
        if sha == state.get("skip"):
            return "skipped", sha
        marker = nxt / COMMIT
        if marker.is_file() and marker.read_text(encoding="utf-8").strip() == sha:
            return "prepared", sha  # prepared earlier, still waiting for the swap
        shutil.rmtree(nxt, ignore_errors=True)
        unpack(fetch_archive(sha), nxt)
        if _requirements(home / "app") != _requirements(nxt):
            install(home, nxt / "requirements.txt")
        # Written last: the command swaps only a folder that has it.
        marker.write_text(sha + "\n", encoding="utf-8")
        return "prepared", sha
    except Exception as exc:  # any failure leaves the installed copy as it was
        shutil.rmtree(nxt, ignore_errors=True)
        if force:
            print(f"sponsorscan could not update: {exc}. Check your connection and run "
                  "`sponsorscan update` again.", file=sys.stderr)
        return "failed", None


def skip(home: Path, sha: str) -> None:
    state = load_state(home)
    state["skip"] = sha
    save_state(home, state)


def keep_data(home: Path, dest: Path) -> Path:
    """Move the user's files out of the install folder; returns where they went."""
    if dest.exists() and any(dest.iterdir()):
        dest = dest.with_name(f"{dest.name}-{time.strftime('%Y%m%d-%H%M%S')}")
    for item in sorted(home.iterdir()):
        if (item.name in INSTALL_PARTS or item.name.startswith(".install-")
                or item.name in (SECRETS, SECRETS + ".tmp")):
            continue
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(item), str(dest / item.name))
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Keep an installed sponsorscan current.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check_cmd = sub.add_parser("check", help="Prepare app.next/ when main has moved on")
    check_cmd.add_argument("--force", action="store_true", help="Check now, not once a day")
    skip_cmd = sub.add_parser("skip", help="Stop updating to this commit")
    skip_cmd.add_argument("sha")
    keep_cmd = sub.add_parser("keep-data", help="Move the user's files out before uninstalling")
    keep_cmd.add_argument("dest")
    args = parser.parse_args(argv)
    home = Path(os.environ.get("SPONSORSCAN_HOME") or Path(__file__).resolve().parent.parent)

    if args.cmd == "skip":
        skip(home, args.sha)
        return 0
    if args.cmd == "keep-data":
        print(f"Your data is in {keep_data(home, Path(args.dest).expanduser())}")
        return 0
    status, sha = check(home, force=args.force)
    if args.force and status == "up to date":
        print(f"sponsorscan is up to date ({sha[:7]}).")
    elif args.force and status == "skipped":
        print(f"main is still on {sha[:7]}, the version you undid. sponsorscan will update "
              "when a newer one lands.")
    return 1 if args.force and status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
