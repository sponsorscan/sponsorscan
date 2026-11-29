# Installer and Self-Updating Install Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One copied command installs SponsorScan into `~/.sponsorscan` with no prerequisites, puts a `sponsorscan` command on PATH, opens the dashboard, and keeps the copy current with `main` once a day, with `update --undo`.

**Architecture:** `install.sh` / `install.ps1` use a pinned `uv` to fetch Python 3.12 and the dependencies, unpack the code of `main`'s latest commit into `app/`, and copy a launcher (`installer/sponsorscan.sh`, `installer/sponsorscan.cmd`) into `bin/`. The launcher runs SponsorScan from the install folder; once a day `updater.py` prepares the next commit in `app.next/`, and the launcher swaps folders after Python exits. Two small code prerequisites make an install folder work: the company list falls back to the shipped file, and "wrote" messages print full paths.

**Tech Stack:** Python 3.10+ (stdlib only in `updater.py`), POSIX sh, Windows PowerShell 5.1 and cmd, uv 0.13.8, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-11-28-installer-design.md`

## Global Constraints

- Repository code supports Python 3.10 and newer (CI tests 3.10 and 3.12); an installed copy always runs Python 3.12.
- uv is pinned to `0.13.8` (installer URLs `https://astral.sh/uv/0.13.8/install.sh` and `.../install.ps1`, which honor `UV_UNMANAGED_INSTALL`).
- Default install folder: `~/.sponsorscan` (`%USERPROFILE%\.sponsorscan` on Windows), overridable with `SPONSORSCAN_HOME`.
- Code comes from `https://api.github.com/repos/sponsorscan/sponsorscan/commits/main` and `https://codeload.github.com/sponsorscan/sponsorscan/tar.gz/<sha>`; the tarball's one top-level folder is `sponsorscan-<sha>/`.
- Daily check: at most every 24 hours, 5-second lookup timeout, silent when offline.
- Tests under `tests/` never touch the network.
- Prose, comments and messages: no em dashes; comments say why, not what; errors say what to do next (AGENTS.md conventions).
- `main` is protected: every change lands through a PR titled `type(scope): summary`, squash-merged, body filled from `.github/pull_request_template.md`. No co-author or "Generated with" trailers in commits or PRs.
- Run before every commit: `.venv/Scripts/python.exe -m pytest tests -q`, `.venv/Scripts/python.exe selftest.py`, `.venv/Scripts/python.exe -m ruff check .` (on macOS/Linux, `.venv/bin/python`).

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `sponsorscan.py` | modify | `CODE_DIR`, `default_companies()`, `discover_base()`, defaults that use them, full paths in "wrote" messages |
| `local_dashboard.py` | modify | dashboard's own default company list uses `default_companies()` |
| `sponsor_daily_report.py` | modify | full paths in "wrote" messages |
| `updater.py` | create | daily check, prepare `app.next/`, skip, keep data; stdlib only |
| `installer/sponsorscan.sh` | create | launcher for macOS/Linux: run from the install folder, swap, update, undo, uninstall |
| `installer/sponsorscan.cmd` | create | the same launcher for Windows |
| `install.sh` | create | installer for macOS/Linux |
| `install.ps1` | create | installer for Windows |
| `.gitattributes` | create | keep `.sh` files LF and `.cmd` files CRLF |
| `.github/workflows/install.yml` | create | runs both installers on three OSes, then update and undo |
| `tests/test_sponsorscan.py`, `tests/test_local_dashboard.py`, `tests/test_report_end_to_end.py`, `tests/test_updater.py` | modify/create | tests |
| `README.md`, `docs/REFERENCE.md`, `AGENTS.md` | modify | docs |
| `sponsorscan-site/dist/_redirects`, `dist/app.js`, `dist/index.html` | modify (private site repo) | install URLs and setup section |

Delivery is three PRs: Tasks 1-3 (prerequisites), Tasks 4-10 (installer, with the spec and this plan), Task 11 (website).

---

## PR 1: prerequisites

### Task 1: The company list falls back to the shipped file

**Files:**
- Modify: `sponsorscan.py` (constants near `DB_PATH` at line 56; `cmd_discover` merge block around line 1535; parser defaults at lines ~1876, ~1929, ~1938)
- Modify: `local_dashboard.py:425`
- Test: `tests/test_sponsorscan.py`, `tests/test_local_dashboard.py`

**Interfaces:**
- Produces: `sponsorscan.CODE_DIR: Path`; `sponsorscan.default_companies() -> str`; `sponsorscan.discover_base(out: str, merge: bool) -> dict`.

- [ ] **Step 1: Create the branch**

```bash
git fetch -q origin && git switch -c feat/shipped-company-list origin/main
grep -n "CODE_DIR\|def default_companies\|def discover_base" sponsorscan.py   # expect no output
```

- [ ] **Step 2: Write the failing tests** (append to `tests/test_sponsorscan.py`, before the `# ----- senior titles` divider)

```python
def test_default_companies_is_the_shipped_list_without_a_local_one(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.chdir(tmp_path)
    shipped = Path(ss.__file__).resolve().parent / "companies.yaml"
    assert ss.default_companies() == str(shipped)
    (tmp_path / "companies.yaml").write_text("companies: {}\n", encoding="utf-8")
    assert ss.default_companies() == "companies.yaml"


def test_discover_extends_the_shipped_list_when_out_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    base = ss.discover_base("companies.yaml", merge=True)
    assert any(entry["slug"] == "stripe" for entry in base["greenhouse"])


def test_discover_adds_to_out_when_it_exists(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "companies.yaml").write_text("companies:\n  lever:\n    - {slug: acme}\n",
                                             encoding="utf-8")
    assert ss.discover_base("companies.yaml", merge=True) == {"lever": [{"slug": "acme"}]}
    assert ss.discover_base("companies.yaml", merge=False) == {}
```

Append to `tests/test_local_dashboard.py`:

```python
def test_dashboard_reads_the_shipped_company_list_from_another_folder(tmp_path, monkeypatch):
    import local_dashboard
    monkeypatch.chdir(tmp_path)
    app = local_dashboard.Dashboard(tmp_path / "jobs.db", tmp_path / "workspace")
    try:
        assert app.companies == Path(local_dashboard.__file__).resolve().parent / "companies.yaml"
    finally:
        app.close()
```

(`Path` is already imported at the top of `tests/test_local_dashboard.py`; if not, add `from pathlib import Path`.)

- [ ] **Step 3: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests -q -k "default_companies or discover_extends or discover_adds or shipped_company_list"`
Expected: 4 failures, `AttributeError: module 'sponsorscan' has no attribute 'default_companies'` / `'discover_base'`, and the dashboard test asserting `.../tmp.../companies.yaml == .../sponsorscan/companies.yaml`.

- [ ] **Step 4: Implement**

In `sponsorscan.py`, directly after the `DB_PATH = ...` line (line 56):

```python
# The folder this file lives in. An installed copy runs from its data folder,
# with the code in app/, so shipped files are found from here, not the cwd.
CODE_DIR = Path(__file__).resolve().parent


def default_companies():
    """./companies.yaml when there is one, else the list shipped beside the code.

    In an installed copy companies.yaml exists in the data folder only once the
    user has customized the list (by hand or with discover), so each update's
    list reaches everyone else. In a clone both are the same file.
    """
    return "companies.yaml" if os.path.isfile("companies.yaml") else str(CODE_DIR / "companies.yaml")
```

Add `discover_base` directly above `def cmd_discover(args):`:

```python
def discover_base(out, merge):
    """The company list discover adds its finds to.

    --out when it exists; otherwise the default list, so a first discover in an
    installed copy extends the shipped employers instead of starting empty.
    """
    if not merge:
        return {}
    source = out if os.path.exists(out) else default_companies()
    if not os.path.exists(source):
        return {}
    with open(source, encoding="utf-8") as fh:
        return (yaml.safe_load(fh) or {}).get("companies") or {}
```

In `cmd_discover`, replace:

```python
    existing = {}
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as fh:
            cfg = yaml.safe_load(fh) or {}
        if args.merge:
            existing = cfg.get("companies") or {}
```

with:

```python
    existing = discover_base(args.out, args.merge)
```

In `main()`, change the three `--companies` defaults (fetch-jobs `b.add_argument("--companies", default="companies.yaml")`, doctor `doc.add_argument("--companies", default="companies.yaml")`, dashboard `dashboard.add_argument("--companies", default="companies.yaml")`) to `default=default_companies()`. Leave discover's `--out` default as `"companies.yaml"`.

In `local_dashboard.py`, replace line 425:

```python
        self.companies = Path(companies or "companies.yaml").resolve()
```

with:

```python
        if not companies:
            # Imported here: sponsorscan imports this module lazily as well.
            from sponsorscan import default_companies
            companies = default_companies()
        self.companies = Path(companies).resolve()
```

- [ ] **Step 5: Run the tests**

Run: `.venv/Scripts/python.exe -m pytest tests -q`, `.venv/Scripts/python.exe selftest.py`, `.venv/Scripts/python.exe -m ruff check .`
Expected: all pass (the suite count grows by 4).

- [ ] **Step 6: Commit**

```bash
git add sponsorscan.py local_dashboard.py tests/test_sponsorscan.py tests/test_local_dashboard.py
git commit -m "feat(companies): fall back to the shipped list when there is no local companies.yaml"
```

### Task 2: "Wrote" messages print full paths

**Files:**
- Modify: `sponsor_daily_report.py:1547-1550`; `sponsorscan.py` lines ~693 (export-lca), ~1565 (discover), ~1796 (report), ~1822 (setup)
- Test: `tests/test_report_end_to_end.py`

- [ ] **Step 1: Write the failing test** (append to `tests/test_report_end_to_end.py`)

```python
def test_output_paths_are_printed_in_full(workspace):
    result = subprocess.run(
        [sys.executable, str(REPO / "sponsor_daily_report.py"),
         "--db", str(workspace / "sponsorscan.db"),
         "--out", "all.csv", "--new-out", "new.csv", "--state", "state.json",
         "--hours", "48", "--min-score", "0"],
        capture_output=True, text=True, cwd=str(workspace))
    assert result.returncode == 0, result.stdout + result.stderr
    assert str((workspace / "all.csv").resolve()) in result.stdout
    assert str((workspace / "new.csv").resolve()) in result.stdout
```

- [ ] **Step 2: Run it to see it fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_end_to_end.py -q -k printed_in_full`
Expected: FAIL, the assertion shows `to all.csv` without the folder.

- [ ] **Step 3: Implement**

`sponsor_daily_report.py`, replace the three `Wrote` prints with:

```python
    print(f"Wrote {len(results):,} jobs posted within the last {args.hours:g} hours "
          f"to {Path(args.out).resolve()}")
    print(f"Wrote {len(new_results):,} jobs new since the previous run to "
          f"{Path(args.new_out).resolve()}")
    print(f"Wrote {len(dropped):,} dropped jobs, each with its reason, to "
          f"{Path(args.dropped_out).resolve()}")
```

`sponsorscan.py`:
- report: `print(f"Wrote {len(results)} rows to {args.out}")` becomes `print(f"Wrote {len(results)} rows to {os.path.abspath(args.out)}")`
- discover: `f"Added {added:,} new; {total:,} companies now in {args.out}.")` becomes `f"Added {added:,} new; {total:,} companies now in {os.path.abspath(args.out)}.")`
- setup: `print(f"\nWrote {path}\n")` becomes `print(f"\nWrote {Path(path).resolve()}\n")`
- export-lca: in `print(f"Wrote {out} (...`, change only the first `{out}` to `{out.resolve()}` and `and {pointer}.` to `and {pointer.resolve()}.`; leave the `gh release upload` hint as it is.

- [ ] **Step 4: Run the checks** (pytest, selftest, ruff). Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add sponsor_daily_report.py sponsorscan.py tests/test_report_end_to_end.py
git commit -m "feat(report): print the full path of every file a command writes"
```

### Task 3: Open PR 1

- [ ] **Step 1: Push and open the PR** with title `feat(companies): find the shipped company list and print full output paths from any folder`. Body from the template: what changes (two bullets above), why (an installed copy runs from its data folder; see the spec), how tested (the five new tests failed first; full suite, selftest, ruff), type "New feature".

```bash
git push -u origin feat/shipped-company-list
gh pr create --repo sponsorscan/sponsorscan --base main --head feat/shipped-company-list \
  --title "feat(companies): find the shipped company list and print full output paths from any folder" \
  --body-file "$TEMP/pr-prereq.md"   # written from the template as described above
```

- [ ] **Step 2: Ask the user to merge.** PR 2 builds on it.

---

## PR 2: installer, updater and docs

Branch: `feat/installer` (already holds the spec commit). After PR 1 merges: `git switch feat/installer && git rebase origin/main`.

### Task 4: `updater.py`

**Files:**
- Create: `updater.py`
- Test: `tests/test_updater.py`

**Interfaces:**
- Produces (used by the launchers in Task 5 and the CI job in Task 8):
  - CLI: `python app/updater.py check [--force]` exits 0, except 1 when `--force` and the update failed; `python app/updater.py skip SHA`; `python app/updater.py keep-data DEST` prints `Your data is in <path>`.
  - Files: `app/.sponsorscan-commit` (one line: the 40-character commit, or `local`), `.sponsorscan-install.json` (`{"last_check": <unix seconds>, "skip": "<sha>"}`), `app.next/` is complete only when `app.next/.sponsorscan-commit` exists.
  - Python: `check(home, force=False, now=None, fetch=None, fetch_archive=None, install=None) -> tuple[str, str | None]` (the three callables default to `latest_commit`, `download`, `install_requirements` at call time) with status in `{"not due", "up to date", "skipped", "prepared", "failed"}`.

- [ ] **Step 1: Write the failing tests** (`tests/test_updater.py`)

```python
"""The updater prepares app.next/ and never harms the installed copy."""

import io
import json
import tarfile
import urllib.error

import pytest

import updater

OLD, NEW = "a" * 40, "b" * 40


def tarball(files, top="sponsorscan-" + NEW):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(f"{top}/{name}" if top else name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


@pytest.fixture
def home(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / updater.COMMIT).write_text(OLD + "\n", encoding="utf-8")
    (app / "requirements.txt").write_text("requests\n", encoding="utf-8")
    (app / "sponsorscan.py").write_text("old\n", encoding="utf-8")
    return tmp_path


def run_check(home, files=None, latest=NEW, installs=None, **kwargs):
    files = files or {"sponsorscan.py": "new\n", "requirements.txt": "requests\n"}
    return updater.check(home, fetch=lambda: latest, fetch_archive=lambda sha: tarball(files),
                         install=lambda h, req: (installs if installs is not None else []).append(req),
                         **kwargs)


def test_a_check_is_due_after_a_day_and_not_before():
    assert updater.due({}, now=1000)
    assert not updater.due({"last_check": 1000}, now=1000 + 3600)
    assert updater.due({"last_check": 1000}, now=1000 + 24 * 3600)


def test_a_newer_commit_is_prepared_beside_the_installed_one(home):
    assert run_check(home, force=True) == ("prepared", NEW)
    assert (home / "app.next" / "sponsorscan.py").read_text() == "new\n"
    assert (home / "app.next" / updater.COMMIT).read_text().strip() == NEW
    assert (home / "app" / "sponsorscan.py").read_text() == "old\n"


def test_nothing_is_prepared_when_up_to_date(home):
    assert run_check(home, latest=OLD, force=True) == ("up to date", OLD)
    assert not (home / "app.next").exists()


def test_checks_wait_a_day(home):
    assert run_check(home, now=5000)[0] == "prepared"
    assert run_check(home, now=5000 + 60)[0] == "not due"


def test_the_undone_commit_is_skipped(home):
    updater.skip(home, NEW)
    assert run_check(home, force=True) == ("skipped", NEW)
    assert not (home / "app.next").exists()


def test_changed_requirements_are_installed_before_the_update_counts_as_ready(home):
    installs = []
    files = {"sponsorscan.py": "new\n", "requirements.txt": "requests\nrich\n"}
    assert run_check(home, files=files, installs=installs, force=True)[0] == "prepared"
    assert installs == [home / "app.next" / "requirements.txt"]


def test_a_failed_dependency_install_leaves_the_installed_copy(home):
    def broken(h, requirements):
        raise RuntimeError("no network")

    files = {"sponsorscan.py": "new\n", "requirements.txt": "rich\n"}
    result = updater.check(home, force=True, fetch=lambda: NEW,
                           fetch_archive=lambda sha: tarball(files), install=broken)
    assert result == ("failed", None)
    assert not (home / "app.next").exists()
    assert (home / "app" / updater.COMMIT).read_text().strip() == OLD


def test_an_offline_check_is_quiet_and_waits_a_day(home):
    def offline():
        raise urllib.error.URLError("no route to host")

    assert updater.check(home, now=9000, fetch=offline) == ("failed", None)
    assert json.loads((home / updater.STATE).read_text())["last_check"] == 9000


def test_an_archive_that_escapes_its_folder_is_refused(home):
    evil = tarball({"../evil.txt": "x"}, top="")
    with pytest.raises((tarfile.TarError, ValueError)):
        updater.unpack(evil, home / "app.next")
    assert not (home / "evil.txt").exists()


def test_uninstall_keeps_only_the_users_files(home):
    for name in ("bin", ".venv", "python", "cache"):
        (home / name).mkdir()
    (home / updater.STATE).write_text("{}")
    (home / "sponsorscan.db").write_text("db")
    (home / "profiles").mkdir()
    dest = updater.keep_data(home, home.parent / f"kept-{home.name}")
    assert sorted(p.name for p in dest.iterdir()) == ["profiles", "sponsorscan.db"]
    assert (home / "app").exists() and (home / "bin").exists()


def test_update_command_says_when_already_current(home, monkeypatch, capsys):
    monkeypatch.setenv("SPONSORSCAN_HOME", str(home))
    monkeypatch.setattr(updater, "latest_commit", lambda: OLD)
    assert updater.main(["check", "--force"]) == 0
    assert "up to date" in capsys.readouterr().out
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_updater.py -q`
Expected: collection error `ModuleNotFoundError: No module named 'updater'`.

- [ ] **Step 3: Implement `updater.py`**

```python
"""Keep an installed copy of SponsorScan current with main.

install.sh and install.ps1 install SponsorScan into one folder
(docs/REFERENCE.md#installed-copy):

    bin/            the `sponsorscan` command, and uv
    app/            the code of one commit of main, named in app/.sponsorscan-commit
    app.next/       a newer commit, prepared here and swapped in by the command
    app.previous/   the code before the last swap, for `sponsorscan update --undo`
    .venv/          the dependencies, shared by every version

This module only prepares app.next/. The `sponsorscan` command renames the
folders after Python has exited, because Windows will not rename a folder whose
files are open. It never touches the user's data, and a failure at any step
leaves the installed copy as it was.

The command calls it as:

    python app/updater.py check [--force]   prepare app.next/ if main has moved on
    python app/updater.py skip SHA          stop updating to SHA (after --undo)
    python app/updater.py keep-data DEST    move the user's files out (uninstall)

Environment variables:

SPONSORSCAN_HOME
    The install folder. Set by the command; defaults to the folder above app/.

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
    return now - float(state.get("last_check") or 0) >= CHECK_EVERY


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
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            if hasattr(tarfile, "data_filter"):
                tar.extractall(root, filter="data")
            else:
                # Pythons without extraction filters: refuse anything that would
                # land outside the folder or link elsewhere.
                for member in tar.getmembers():
                    target = (root / member.name).resolve()
                    if member.issym() or member.islnk() or root not in (target, *target.parents):
                        raise ValueError(f"the archive holds an unsafe path: {member.name}")
                tar.extractall(root)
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
            print(f"SponsorScan could not update: {exc}. Check your connection and run "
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
        if item.name in INSTALL_PARTS or item.name.startswith(".install-"):
            continue
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(item), str(dest / item.name))
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Keep an installed SponsorScan current.")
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
        print(f"SponsorScan is up to date ({sha[:7]}).")
    elif args.force and status == "skipped":
        print(f"main is still on {sha[:7]}, the version you undid. SponsorScan will update "
              "when a newer one lands.")
    return 1 if args.force and status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_updater.py -q`, then the full checks.
Expected: 11 passed; full suite, selftest and ruff pass.

- [ ] **Step 5: Commit**

```bash
git add updater.py tests/test_updater.py
git commit -m "feat(install): prepare the next commit of main for an installed copy, once a day"
```

### Task 5: The launchers

**Files:**
- Create: `installer/sponsorscan.sh`, `installer/sponsorscan.cmd`, `.gitattributes`

**Interfaces:**
- Consumes: `updater.py` CLI and files from Task 4.
- Produces: the `sponsorscan` command. Both derive the install folder from their own location (`bin/..`), so they are copied verbatim, with no templating. Exit codes: the SponsorScan command's own, or 1 for a failed `update`/`undo`.

- [ ] **Step 1: Write `.gitattributes`**

```
# Launchers and installers: POSIX shells need LF, and cmd misreads labels in
# LF-only batch files.
*.sh  text eol=lf
*.cmd text eol=crlf
```

- [ ] **Step 2: Write `installer/sponsorscan.sh`**

```sh
#!/bin/sh
# The `sponsorscan` command of an installed copy, copied into bin/ by install.sh.
#
# It runs SponsorScan from the install folder, so the database, profiles and
# reports live there whichever folder it is started from. Once a day it lets
# app/updater.py prepare a newer commit of main in app.next/, which it swaps in
# here, after Python has exited. docs/REFERENCE.md#installed-copy has the details.
SPONSORSCAN_HOME="$(cd "$(dirname "$0")/.." && pwd -P)" || exit 1
export SPONSORSCAN_HOME
export UV_PYTHON_INSTALL_DIR="$SPONSORSCAN_HOME/python" UV_CACHE_DIR="$SPONSORSCAN_HOME/cache"
cd "$SPONSORSCAN_HOME" || exit 1
PY="$SPONSORSCAN_HOME/.venv/bin/python"

short() { cut -c1-7 "$1/.sponsorscan-commit" 2>/dev/null; }

# app.next/ counts only once updater.py has written its commit file, last.
swap() {
  [ -f app.next/.sponsorscan-commit ] || return 0
  rm -rf app.previous
  mv app app.previous || return 0
  if mv app.next app; then
    echo "Updated SponsorScan to $(short app)."
  else
    mv app.previous app
  fi
}

case "${1:-}" in
  update)
    if [ "${2:-}" = "--undo" ]; then
      [ -d app.previous ] || { echo "There is no earlier version to go back to." >&2; exit 1; }
      "$PY" app/updater.py skip "$(cat app/.sponsorscan-commit)"
      rm -rf app.undone
      mv app app.undone && mv app.previous app && rm -rf app.undone || exit 1
      echo "Back on $(short app). SponsorScan skips the version you undid and updates again when a newer one lands."
      exit 0
    fi
    "$PY" app/updater.py check --force || exit 1
    swap
    exit 0
    ;;
  uninstall)
    printf 'Remove SponsorScan from %s? [y/N] ' "$SPONSORSCAN_HOME"
    read -r answer
    case "$answer" in [yY]*) ;; *) echo "Nothing was removed."; exit 0 ;; esac
    printf 'Delete your data too (database, profiles, reports)? [y/N] '
    read -r wipe
    case "$wipe" in
      [yY]*) ;;
      *) "$PY" app/updater.py keep-data "$HOME/sponsorscan-data" || exit 1 ;;
    esac
    for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile"; do
      if [ -f "$rc" ] && grep -q '# added by SponsorScan' "$rc"; then
        # cat into the file, not mv, so a symlinked dotfile stays a symlink.
        grep -v '# added by SponsorScan' "$rc" > "$rc.sponsorscan" && cat "$rc.sponsorscan" > "$rc"
        rm -f "$rc.sponsorscan"
      fi
    done
    rm -f "$HOME/.config/fish/conf.d/sponsorscan.fish"
    cd "$HOME" && rm -rf "$SPONSORSCAN_HOME"
    echo "SponsorScan is uninstalled. Open a new terminal to drop it from PATH."
    exit 0
    ;;
esac

[ -n "${SPONSORSCAN_NO_UPDATE:-}" ] || "$PY" app/updater.py check 2>/dev/null
swap
exec "$PY" app/sponsorscan.py "$@"
```

- [ ] **Step 3: Write `installer/sponsorscan.cmd`** (CRLF line endings; `.gitattributes` enforces them)

```bat
@echo off
rem The `sponsorscan` command of an installed copy, copied into bin\ by install.ps1.
rem
rem It runs SponsorScan from the install folder, so the database, profiles and
rem reports live there whichever folder it is started from. Once a day it lets
rem app\updater.py prepare a newer commit of main in app.next\, which it swaps in
rem here, after Python has exited, because Windows will not rename a folder whose
rem files are open. docs/REFERENCE.md#installed-copy has the details.
setlocal
for %%I in ("%~dp0..") do set "SPONSORSCAN_HOME=%%~fI"
set "UV_PYTHON_INSTALL_DIR=%SPONSORSCAN_HOME%\python"
set "UV_CACHE_DIR=%SPONSORSCAN_HOME%\cache"
cd /d "%SPONSORSCAN_HOME%" || exit /b 1
set "PY=%SPONSORSCAN_HOME%\.venv\Scripts\python.exe"

if /i "%~1"=="update" goto update
if /i "%~1"=="uninstall" goto uninstall
if not defined SPONSORSCAN_NO_UPDATE "%PY%" app\updater.py check 2>nul
call :swap
"%PY%" app\sponsorscan.py %*
exit /b %ERRORLEVEL%

:update
if /i "%~2"=="--undo" goto undo
"%PY%" app\updater.py check --force || exit /b 1
call :swap
exit /b 0

:undo
if not exist app.previous (
  echo There is no earlier version to go back to. 1>&2
  exit /b 1
)
set /p CURRENT=<app\.sponsorscan-commit
"%PY%" app\updater.py skip %CURRENT%
if exist app.undone rmdir /s /q app.undone
move app app.undone >nul || exit /b 1
move app.previous app >nul || (move app.undone app >nul & exit /b 1)
rmdir /s /q app.undone
set /p CURRENT=<app\.sponsorscan-commit
echo Back on %CURRENT:~0,7%. SponsorScan skips the version you undid and updates again when a newer one lands.
exit /b 0

:uninstall
set "ANSWER="
set /p ANSWER=Remove SponsorScan from %SPONSORSCAN_HOME%? [y/N] 
if /i not "%ANSWER%"=="y" if /i not "%ANSWER%"=="yes" (
  echo Nothing was removed.
  exit /b 0
)
set "WIPE="
set /p WIPE=Delete your data too (database, profiles, reports)? [y/N] 
if /i not "%WIPE%"=="y" if /i not "%WIPE%"=="yes" (
  "%PY%" app\updater.py keep-data "%USERPROFILE%\sponsorscan-data" || exit /b 1
)
powershell -NoProfile -Command "$bin = '%SPONSORSCAN_HOME%\bin'; $p = [Environment]::GetEnvironmentVariable('Path', 'User'); [Environment]::SetEnvironmentVariable('Path', (($p -split ';') | Where-Object { $_ -and $_ -ne $bin }) -join ';', 'User')"
cd /d "%USERPROFILE%"
echo SponsorScan is uninstalled. Open a new terminal to drop it from PATH.
rem (goto) ends this batch file first, so the folder holding it can be deleted.
(goto) 2>nul & rmdir /s /q "%SPONSORSCAN_HOME%"

:swap
if not exist app.next\.sponsorscan-commit exit /b 0
if exist app.previous rmdir /s /q app.previous
move app app.previous >nul 2>nul || exit /b 0
move app.next app >nul 2>nul || (move app.previous app >nul & exit /b 0)
set /p CURRENT=<app\.sponsorscan-commit
echo Updated SponsorScan to %CURRENT:~0,7%.
exit /b 0
```

- [ ] **Step 4: Check the files mechanically**

```bash
git add .gitattributes installer/ && git ls-files --eol installer/   # expect i/lf for .sh, i/crlf... or w/crlf for .cmd
sh -n installer/sponsorscan.sh && echo "sh syntax ok"
```

The launchers are exercised end to end by the installers (Tasks 6-7, run locally) and the CI job (Task 8).

- [ ] **Step 5: Commit**

```bash
git commit -m "feat(install): add the sponsorscan command for installed copies"
```

### Task 6: `install.sh`

**Files:** Create: `install.sh`

**Interfaces:**
- Consumes: `installer/sponsorscan.sh` inside the downloaded code; `updater.py` file formats.
- Env: `SPONSORSCAN_HOME`, `SPONSORSCAN_SOURCE`, `SPONSORSCAN_NO_START`.

- [ ] **Step 1: Write `install.sh`**

```sh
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
```

- [ ] **Step 2: Check syntax** (the full run happens in CI, Task 8, since this machine is Windows)

Run: `sh -n install.sh && echo ok`
Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add install.sh && git commit -m "feat(install): add the macOS and Linux installer"
```

### Task 7: `install.ps1`

**Files:** Create: `install.ps1`

- [ ] **Step 1: Write `install.ps1`**

```powershell
# Installs SponsorScan for this user, with nothing to set up first:
#
#     powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.pages.dev/install.ps1 | iex"
#
# Everything goes into one folder: uv (Astral's Python installer) at a pinned
# version, the code of main's latest commit, Python 3.12 and the dependencies.
# It adds a `sponsorscan` command to PATH and opens the dashboard. On a copy that
# is already installed, it updates it instead. docs/REFERENCE.md#installed-copy
# describes the result.
#
# Environment variables:
#
# SPONSORSCAN_HOME      Where to install. Default: %USERPROFILE%\.sponsorscan
# SPONSORSCAN_SOURCE    A local checkout to install instead of downloading main (CI)
# SPONSORSCAN_NO_START  Set to 1 to finish without opening the dashboard
#
# Errors are thrown, not exited: pasted straight into a PowerShell window, `exit`
# would close the window, while a throw prints the message and returns.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads crawl in PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$UvVersion = '0.13.8'
$Repo = 'sponsorscan/sponsorscan'
$InstallDir = if ($env:SPONSORSCAN_HOME) { $env:SPONSORSCAN_HOME } else { Join-Path $env:USERPROFILE '.sponsorscan' }
$Bin = Join-Path $InstallDir 'bin'
$Launcher = Join-Path $Bin 'sponsorscan.cmd'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallDir 'python'
$env:UV_CACHE_DIR = Join-Path $InstallDir 'cache'
$env:UV_PYTHON_PREFERENCE = 'only-managed'

if ((Test-Path (Join-Path $InstallDir 'app\.sponsorscan-commit')) -and -not $env:SPONSORSCAN_SOURCE) {
    Write-Host "SponsorScan is already installed in $InstallDir, so this updates it."
    & $Launcher update
    return
}

New-Item -ItemType Directory -Force -Path $Bin | Out-Null
# Inside the install folder, so the final move never crosses drives.
$Tmp = Join-Path $InstallDir ('.install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Tmp | Out-Null

try {
    Write-Host "Installing SponsorScan into $InstallDir"

    Write-Host "  1/4  uv $UvVersion"
    $env:UV_UNMANAGED_INSTALL = $Bin
    & powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/$UvVersion/install.ps1 | iex" | Out-Null
    Remove-Item Env:UV_UNMANAGED_INSTALL
    $Uv = Join-Path $Bin 'uv.exe'
    if (-not (Test-Path $Uv)) {
        throw "uv could not be downloaded from astral.sh. If your network blocks it, install from source: https://github.com/$Repo#install-from-source"
    }

    Write-Host "  2/4  SponsorScan's code"
    $App = Join-Path $Tmp 'app'
    if ($env:SPONSORSCAN_SOURCE) {
        New-Item -ItemType Directory -Path $App | Out-Null
        Get-ChildItem -Force $env:SPONSORSCAN_SOURCE |
            Where-Object { $_.Name -notin @('.git', '.venv') -and $_.Extension -ne '.db' } |
            Copy-Item -Destination $App -Recurse -Force
        $Sha = 'local'
    } else {
        try {
            $Sha = (Invoke-RestMethod -UseBasicParsing -Headers @{ 'User-Agent' = 'sponsorscan-installer' } "https://api.github.com/repos/$Repo/commits/main").sha
            $Tarball = Join-Path $Tmp 'code.tar.gz'
            Invoke-WebRequest -UseBasicParsing "https://codeload.github.com/$Repo/tar.gz/$Sha" -OutFile $Tarball
        } catch {
            throw "the code could not be downloaded from GitHub ($($_.Exception.Message)). Check your connection and run this again."
        }
        tar -xzf $Tarball -C $Tmp
        if ($LASTEXITCODE) { throw "the code could not be unpacked. This needs Windows 10 (1803) or newer, which ships tar." }
        Rename-Item (Join-Path $Tmp "sponsorscan-$Sha") 'app'
    }
    [IO.File]::WriteAllText((Join-Path $App '.sponsorscan-commit'), "$Sha`n")

    Write-Host "  3/4  Python 3.12 and the dependencies"
    & $Uv python install 3.12 -q
    if ($LASTEXITCODE) { throw "uv could not install Python 3.12." }
    $Venv = Join-Path $InstallDir '.venv'
    if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv }
    & $Uv venv -q --python 3.12 $Venv
    if ($LASTEXITCODE) { throw "the Python environment could not be created." }
    & $Uv pip install -q --python (Join-Path $Venv 'Scripts\python.exe') -r (Join-Path $App 'requirements.txt')
    if ($LASTEXITCODE) { throw "the dependencies could not be installed. Check your connection and run this again." }
    $Target = Join-Path $InstallDir 'app'
    if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
    Move-Item $App $Target

    Write-Host "  4/4  The sponsorscan command"
    # cmd misreads labels in a batch file without CRLF line endings.
    $Body = [IO.File]::ReadAllText((Join-Path $Target 'installer\sponsorscan.cmd')) -replace "`r?`n", "`r`n"
    [IO.File]::WriteAllText($Launcher, $Body)
    [IO.File]::WriteAllText((Join-Path $InstallDir '.sponsorscan-install.json'),
        ('{"last_check": ' + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + "}`n"))

    $UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not (($UserPath -split ';') -contains $Bin)) {
        $Parts = @($Bin) + @(($UserPath -split ';') | Where-Object { $_ })
        [Environment]::SetEnvironmentVariable('Path', ($Parts -join ';'), 'User')
    }
    $env:Path = "$Bin;$env:Path"
} catch {
    throw "SponsorScan could not be installed: $($_.Exception.Message)"
} finally {
    Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "SponsorScan is installed in $InstallDir"
Write-Host "  Open it from a new terminal:          sponsorscan dashboard"
Write-Host "  It updates itself once a day. Undo:   sponsorscan update --undo"
Write-Host "  Something not working?               sponsorscan doctor"
if (-not $env:SPONSORSCAN_NO_START) {
    Write-Host ""
    Write-Host "Opening the dashboard. Press Ctrl+C to stop it."
    & $Launcher dashboard
}
```

- [ ] **Step 2: Run it for real on this Windows machine, into the scratchpad, from the local checkout**

```powershell
$env:SPONSORSCAN_HOME = "C:\Users\prana\AppData\Local\Temp\claude\5896e77cfd52e4d6\4e20fdfe-4fb0-4672-9799-1a303bb2f75f\scratchpad\install-test"
$env:SPONSORSCAN_SOURCE = "C:\Users\prana\sponsorscan"
$env:SPONSORSCAN_NO_START = "1"
powershell -NoProfile -ExecutionPolicy ByPass -File .\install.ps1
```

Expected: the four steps print, then "SponsorScan is installed in ...". Note: this adds `<scratchpad>\install-test\bin` to the user PATH; Step 4 removes it.

- [ ] **Step 3: Exercise the launcher from another folder**

```powershell
cd $env:TEMP
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" --help          # lists the subcommands
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" doctor          # "OK  Company list  207 boards..." (FAILs for no database are expected)
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" update          # installed "local" differs from main: downloads, swaps, "Updated SponsorScan to xxxxxxx."
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" update --undo   # "Back on local..."
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" update          # "main is still on xxxxxxx, the version you undid..."
```

- [ ] **Step 4: Clean up the test install**: answer `y`, then `y` to the two prompts.

```powershell
& "$env:SPONSORSCAN_HOME\bin\sponsorscan.cmd" uninstall
[Environment]::GetEnvironmentVariable('Path', 'User') -split ';' | Select-String install-test   # expect nothing
Test-Path $env:SPONSORSCAN_HOME                                                                  # expect False
```

- [ ] **Step 5: Commit**

```bash
git add install.ps1 && git commit -m "feat(install): add the Windows installer"
```

### Task 8: CI install job

**Files:** Create: `.github/workflows/install.yml`

- [ ] **Step 1: Write the workflow**

```yaml
name: Install

# Runs the real installers against this checkout on all three systems, then the
# installed command from another folder: help, doctor, a real update from main,
# and undo. tests/ stays offline; this job is where the network is exercised.
on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  install:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, macos-latest, windows-latest]
    runs-on: ${{ matrix.os }}
    timeout-minutes: 20
    env:
      SPONSORSCAN_SOURCE: ${{ github.workspace }}
      SPONSORSCAN_NO_START: "1"
      GITHUB_TOKEN: ${{ github.token }}

    steps:
      - name: Check out repository
        uses: actions/checkout@v4

      # The runner context is not available in job-level env, and the path
      # needs the system's own separator, so a step sets it for the rest.
      - name: Choose the install folder
        shell: pwsh
        run: '"SPONSORSCAN_HOME=$(Join-Path $env:RUNNER_TEMP ''sponsorscan-home'')" >> $env:GITHUB_ENV'

      - name: Install (macOS and Linux)
        if: runner.os != 'Windows'
        run: sh install.sh

      - name: Install (Windows PowerShell 5.1)
        if: runner.os == 'Windows'
        shell: powershell
        run: .\install.ps1

      - name: Use the command from another folder (macOS and Linux)
        if: runner.os != 'Windows'
        working-directory: ${{ runner.temp }}
        run: |
          cmd="$SPONSORSCAN_HOME/bin/sponsorscan"
          commit() { cat "$SPONSORSCAN_HOME/app/.sponsorscan-commit"; }
          "$cmd" --help
          "$cmd" doctor > doctor.txt || true
          cat doctor.txt
          grep -Eq "OK +Company list" doctor.txt
          test "$(commit)" = local
          "$cmd" update
          test "$(commit)" != local
          "$cmd" --help
          "$cmd" update --undo
          test "$(commit)" = local

      - name: Use the command from another folder (Windows)
        if: runner.os == 'Windows'
        shell: cmd
        working-directory: ${{ runner.temp }}
        run: |
          call "%SPONSORSCAN_HOME%\bin\sponsorscan.cmd" --help || exit /b 1
          call "%SPONSORSCAN_HOME%\bin\sponsorscan.cmd" doctor > doctor.txt
          type doctor.txt
          findstr /r /c:"OK  *Company list" doctor.txt || exit /b 1
          call "%SPONSORSCAN_HOME%\bin\sponsorscan.cmd" update || exit /b 1
          findstr /x "local" "%SPONSORSCAN_HOME%\app\.sponsorscan-commit" && exit /b 1
          call "%SPONSORSCAN_HOME%\bin\sponsorscan.cmd" --help || exit /b 1
          call "%SPONSORSCAN_HOME%\bin\sponsorscan.cmd" update --undo || exit /b 1
          findstr /x "local" "%SPONSORSCAN_HOME%\app\.sponsorscan-commit" || exit /b 1
```

- [ ] **Step 2: Validate the YAML locally**

Run: `.venv/Scripts/python.exe -c "import yaml; d = yaml.safe_load(open('.github/workflows/install.yml')); print(list(d['jobs']['install']['steps'][i]['name'] for i in range(6)))"`
Expected: the first six of the seven step names.

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/install.yml && git commit -m "ci(install): run both installers and the installed command on three systems"
```

The job's real run happens on the PR in Task 10.

### Task 9: Documentation

**Files:** Modify: `README.md` (lines 50-116), `docs/REFERENCE.md` (new section before `## Caveats, read these`), `AGENTS.md` (Stage 1, the file table)

- [ ] **Step 1: README Quick start.** Replace lines 50-101 (from `## Quick start` through the `python sponsorscan.py doctor` paragraph) with:

````markdown
## Quick start

Open a terminal (PowerShell on Windows, Terminal on macOS) and paste one line.
Nothing needs installing first: it fetches Python and everything SponsorScan uses
into one folder, `~/.sponsorscan`, then opens the dashboard.

**macOS and Linux**

```bash
curl -LsSf https://sponsorscan.pages.dev/install.sh | sh
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.pages.dev/install.ps1 | iex"
```

The dashboard opens in your browser at **http://127.0.0.1:8765**. Then:

1. **Create your profile:** your work authorization, target roles, skills and
   locations. It stays on your computer.
2. Click **Fetch jobs** to collect current postings, and **Load filing history**
   for each employer's filings. U.S. citizens and permanent residents can skip
   the history.
3. **Open a role** to see why it matched, then save it and track your
   application.

To open it again, run `sponsorscan dashboard` in a new terminal, from any folder.
SponsorScan updates itself once a day; if an update ever causes trouble,
`sponsorscan update --undo` goes back one version. If something isn't working,
`sponsorscan doctor` checks every step and names the one that needs attention.

The installer is [install.sh](install.sh) and [install.ps1](install.ps1), if you
want to read it first. Some antivirus tools flag any script piped into
PowerShell; [installing from source](#install-from-source) avoids that.
````

- [ ] **Step 2: README spreadsheet section.** In `### Prefer a spreadsheet?`, replace the code block and the `python sponsorscan.py setup` sentence with:

````markdown
```bash
sponsorscan load-lca --prebuilt --replace   # filing history; skip if you don't need sponsorship
sponsorscan fetch-jobs --replace            # current postings
sponsorscan report --out matches.csv        # ranked matches
```

`sponsorscan setup` builds a profile in a few questions, for a report ranked
against your own skills. See
[personalized reporting](docs/REFERENCE.md#personalized-reporting). From a source
checkout, write `python sponsorscan.py` in place of `sponsorscan`.

### Install from source

For development, or if your network blocks the installer's downloads. You need
**Python 3.10 or newer** ([download](https://www.python.org/downloads/); on
Windows, tick **Add python.exe to PATH**) and **Git**
([download](https://git-scm.com/downloads)).

<details>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
git clone https://github.com/sponsorscan/sponsorscan.git
cd sponsorscan
python -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python sponsorscan.py dashboard
```

</details>

<details>
<summary><b>macOS and Linux</b></summary>

```bash
git clone https://github.com/sponsorscan/sponsorscan.git
cd sponsorscan
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python sponsorscan.py dashboard
```

</details>

To start it again later, open a terminal in the `sponsorscan` folder, activate
the environment (`.\.venv\Scripts\Activate.ps1` on Windows,
`source .venv/bin/activate` elsewhere) and run `python sponsorscan.py dashboard`.
````

- [ ] **Step 3: REFERENCE.md.** Insert before `## Caveats, read these`:

````markdown
## Installed copy

The one-line installers in the README (`install.sh`, `install.ps1`) put
everything in one folder, `~/.sponsorscan` (`%USERPROFILE%\.sponsorscan` on
Windows):

| Path | Holds |
|---|---|
| `bin/` | the `sponsorscan` command, on PATH, and a private copy of uv |
| `python/`, `.venv/`, `cache/` | Python 3.12 and the dependencies |
| `app/` | the code of one commit of `main`, named in `app/.sponsorscan-commit` |
| `app.previous/` | the code before the last update |
| everything else | your data: `sponsorscan.db`, `profiles/`, the dashboard workspace, reports and state files |

`sponsorscan` runs every command from that folder, so the database and reports
land there whichever folder you start it from; commands print the full path of
each file they write. A `companies.yaml` in the folder (yours, or written by
`discover`) replaces the shipped list; without one, each update's list applies.

**Updates.** Once a day, before a command runs, `sponsorscan` asks GitHub for
`main`'s latest commit (5-second limit; offline, it runs the copy you have). A
newer commit is downloaded into `app.next/`, its new dependencies installed, and
then swapped in for `app/`. Any failure leaves the installed copy as it was.

| Command or variable | Effect |
|---|---|
| `sponsorscan update` | check now |
| `sponsorscan update --undo` | go back to `app.previous/` and skip the undone commit until a newer one lands |
| `sponsorscan uninstall` | remove the folder and the PATH entry; your data moves to `~/sponsorscan-data` unless you choose to delete it |
| `SPONSORSCAN_NO_UPDATE=1` | never check |
| `SPONSORSCAN_HOME` | install somewhere else (read by the installers) |
| `SPONSORSCAN_SOURCE` | install a local checkout instead of downloading `main` (used by CI) |
| `SPONSORSCAN_NO_START=1` | finish installing without opening the dashboard |

Running the installer again on an installed copy updates it. Scheduled runs
from GitHub Actions do not use any of this; they keep working as described in
[GitHub Actions automation](#github-actions-automation).
````

- [ ] **Step 4: AGENTS.md.** Add rows to the file table:

```markdown
| `install.sh`, `install.ps1` | One-line installers into `~/.sponsorscan`; see `docs/REFERENCE.md#installed-copy` |
| `updater.py`, `installer/` | The installed copy's daily self-update and its `sponsorscan` command |
```

Replace the first sentence of `### Stage 1: install and first report` (`Follow \`README.md\`: create a virtual environment, \`pip install -r requirements.txt\`, then`) with:

```markdown
Offer the one-line installer from `README.md` first: it needs nothing installed
and ends with the dashboard open. Have the user run it in their own terminal,
since it opens a browser. Use the source install (virtual environment, `pip
install -r requirements.txt`) for developers or networks that block the
installer's downloads; then run
```

and keep the rest of the paragraph (`` `load-lca --prebuilt --replace`, ... ``).

- [ ] **Step 5: Check no em dashes crept in, then commit**

```bash
grep -n "—" README.md docs/REFERENCE.md AGENTS.md install.sh install.ps1 updater.py installer/* .github/workflows/install.yml   # expect nothing
git add README.md docs/REFERENCE.md AGENTS.md docs/superpowers/plans/2026-11-28-installer.md
git commit -m "docs(install): lead the quick start with the one-line installer"
```

### Task 10: Open PR 2 and watch the install job

- [ ] **Step 1: Run the full checks once more** (pytest, selftest, ruff). Expected: all pass.

- [ ] **Step 2: Push and open the PR**, title `feat(install): one-line installer with a self-updating install`, body from the template: what it does (one paragraph from the spec's goals), linked spec and plan, type "New feature", how tested (unit tests that failed first; the Windows installer run locally through install, doctor, update, undo, update-skip, uninstall; the new Install workflow on three systems), checklist.

- [ ] **Step 3: Watch the Install workflow on all three systems**

```bash
gh pr checks <number> --repo sponsorscan/sponsorscan --watch
```

Expected: `install (ubuntu-latest)`, `install (macos-latest)`, `install (windows-latest)` pass alongside the existing checks. On a failure, read it with `gh run view <run> --log-failed`, fix on the branch, push again.

- [ ] **Step 4: Ask the user to merge.** Offer to add the three install checks to `main`'s required checks once they have passed on a few PRs.

---

## PR 3: website (private repo `C:\Users\prana\sponsorscan-site`)

### Task 11: Install URLs and the setup section

**Files:** Create `dist/_redirects`; modify the setup commands in `dist/app.js` (the `common = 'git clone ...'` block near line 45) and `dist/index.html` ("Requires Python 3.10+ and Git.")

- [ ] **Step 1: After PR 2 is merged, confirm the raw files exist**

```bash
curl -sI https://raw.githubusercontent.com/sponsorscan/sponsorscan/main/install.sh | head -1   # HTTP/2 200
```

- [ ] **Step 2: Write `dist/_redirects`**

```
/install.sh   https://raw.githubusercontent.com/sponsorscan/sponsorscan/main/install.sh   302
/install.ps1  https://raw.githubusercontent.com/sponsorscan/sponsorscan/main/install.ps1  302
```

- [ ] **Step 3: Replace the setup commands** in `dist/app.js` so the macOS/Linux tab shows `curl -LsSf https://sponsorscan.pages.dev/install.sh | sh` and the Windows tab shows `powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.pages.dev/install.ps1 | iex"` (read the current tab code first and keep its structure and copy button). In `dist/index.html`, change `Requires Python 3.10+ and Git.` to `Requires only a terminal.`

- [ ] **Step 4: Preview and show the user** (`node preview.cjs 4173 dist`, screenshot the setup section at desktop and 390px widths). Push only after they approve. After the deploy, confirm the redirect:

```bash
curl -sI https://sponsorscan.pages.dev/install.sh | grep -i "^location"   # the raw GitHub URL
```

---

## Self-review against the spec

- Layout, command from any folder, full paths: Tasks 1-2, 5. Company-list fallback and discover merging into it: Task 1.
- Installing (both OSes, pinned uv, code of main, Python 3.12, PATH, dashboard, `SPONSORSCAN_SOURCE`, `SPONSORSCAN_NO_START`, re-run updates): Tasks 6-7.
- Updating (24 hours, 5-second timeout, prepare then swap after exit, dependency install, failure leaves copy, update, `--undo` with skip, `SPONSORSCAN_NO_UPDATE`, uninstall with data kept): Tasks 4-5.
- Website: Task 11. Docs: Task 9. Testing (unit tests, three-system CI): Tasks 4, 8, 10. Delivery in three PRs: Tasks 3, 10, 11.
