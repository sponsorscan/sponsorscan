# SponsorScan installer and self-updating install

Date: 2026-11-28
Status: approved design, not yet implemented

## Problem

Getting started takes Python 3.10 or newer, Git, and eight commands: clone,
`cd`, create a virtual environment, activate it (with an execution-policy
override on Windows), install dependencies, then run the dashboard. Opening it
again later means finding the folder and activating the environment each time.
Installing Python is where most people get stuck: the "Add python.exe to PATH"
box on Windows, the Microsoft Store alias, the developer-tools prompt on macOS,
the missing `python3-venv` package on Debian and Ubuntu, an old system Python.

A copy cloned once also goes stale. A personal deployment running a copy of the
code from October missed the Workday rate-limit fixes and kept shipping dead
boards for weeks.

## Goals

1. One command, copied from the README or the website, takes a machine with only
   a terminal to an open dashboard. No Python, Git or virtual environment to
   install first.
2. Afterwards, `sponsorscan <command>` works from any terminal and any folder.
3. An installed copy keeps itself current with `main`, at most a day behind, and
   a bad update can be rolled back in one command.
4. Nothing existing changes for people who clone the repository, run it from
   GitHub Actions, or use email, Telegram or Google Sheets alerts.

## Non-goals

- Running the pipeline on a schedule from the user's computer (`sponsorscan run`
  and `sponsorscan schedule`). Those are the next pieces and build on this one.
- Docker, standalone binaries, desktop wrappers and version tags.
- Installing the optional Google Sheets libraries. `doctor` already says how.

## Decisions

| Question | Decision | Why |
|---|---|---|
| Scope | An app-style install in one per-user folder, with a `sponsorscan` command on PATH | A stable home for the command and for the scheduled runs that follow |
| Python | `uv` downloads Python 3.12 and the dependencies | Removes the step people fail at; one known Python version for everyone |
| Getting the code | Download the code of `main`'s latest commit as a zip | No Git required; cloning would bring back the prerequisite `uv` removes |
| Which version | Track `main`, identified by commit | `main` is protected and every merge passes CI on three operating systems; fixes to job boards need to reach people in days, not at release time |
| Updates | Automatic, at most once a day, with `update --undo` | Nobody ends up on a stale copy; undo limits the cost of a bad merge |

## Design

### 1. Layout

```
~/.sponsorscan/                    Windows: %USERPROFILE%\.sponsorscan
  bin/sponsorscan                  the command (sponsorscan.cmd on Windows), on PATH
  bin/updater.py                   the updater's own copy, refreshed after each update
  bin/uv                           a private copy of uv
  python/                          Python 3.12, installed by uv
  .venv/                           SponsorScan's dependencies
  app/                             the code of one commit of main
  app.previous/                    the code before the last update, for --undo
  .sponsorscan-install.json        installed commit, last check, skipped commit
  sponsorscan.db, profiles/,       the user's data, which updates never touch
  .sponsorscan-dashboard/, CSVs,
  state files
```

`SPONSORSCAN_HOME` overrides the location. Code and data are separate folders,
so an update replaces `app/` as a whole and never has to tell the user's files
from the shipped ones.

The command changes into the install folder before running SponsorScan. Every
path SponsorScan already resolves against the working directory (the database,
`profiles/`, the dashboard workspace, state files, report CSVs) therefore lands
in the data folder from any terminal, with no change to those code paths. The
cost is that a relative path the user passes, such as `report --out x.csv`,
also lands there; every command that writes a file prints its full path, so the
file is never hard to find.

uv, its Python and its cache all live inside the folder (`UV_INSTALL_DIR`,
`UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR`), so removing SponsorScan means removing
one folder and one PATH entry.

### 2. The company list

Every command that defaults to `./companies.yaml` (`fetch-jobs`, `doctor`,
`dashboard`, and the dashboard's own default) uses the file in the working
directory when one exists and otherwise the list shipped next to the code. A
user who customizes the list, by editing it or with `discover`, gets a copy in
the data folder that updates leave alone; everyone else gets each update's list
automatically. `discover` keeps writing `./companies.yaml`, and when that file
does not exist yet it merges into the shipped list rather than starting empty.
In a clone, both locations are the same file.

### 3. Installing

One-liners, shown in the README and on the website:

```
macOS / Linux:  curl -LsSf https://sponsorscan.pages.dev/install.sh | sh
Windows:        powershell -ExecutionPolicy ByPass -c "irm https://sponsorscan.pages.dev/install.ps1 | iex"
```

The website redirects both addresses to `install.sh` and `install.ps1` in the
public repository, so the script anyone runs is the one they can read there.

Steps, the same on both:

1. Choose the folder (`SPONSORSCAN_HOME` or `~/.sponsorscan`). If SponsorScan is
   already installed there, run an update instead and stop.
2. Download uv at a pinned version into `bin/`, without letting uv's installer
   edit PATH.
3. Ask the GitHub API for `main`'s latest commit, download that commit's zip
   from `codeload.github.com`, and unpack it into `app/`. `SPONSORSCAN_SOURCE`
   (a local folder or zip) replaces the download, for CI and testing.
4. Install Python 3.12 with uv, create `.venv/`, and install
   `app/requirements.txt` into it.
5. Write `bin/sponsorscan` (and `bin/sponsorscan.cmd` on Windows) and add `bin/`
   to PATH: the user `Path` variable on Windows, and a line in the shell start-up
   files on macOS and Linux (`~/.zshrc`, `~/.bashrc`, fish's config), as uv's own
   installer does.
6. Print where everything lives and how to open it again, then start
   `sponsorscan dashboard`, which opens the browser. `SPONSORSCAN_NO_START=1`
   skips this.

Each download lands in a temporary folder first and moves into place only once
complete, so a failed install leaves nothing half-made. Every failure names the
step that failed and what to try next (for example, a network that blocks
`astral.sh` or `github.com`).

### 4. Updating

The command runs in two phases on each start:

1. **Prepare** (Python, `bin/updater.py`: a copy of `updater.py` that the
   launcher refreshes from `app/` after each update, so a version without a
   working updater can never stop the next one. Running `app/updater.py`
   directly broke `--undo` in testing, when the swapped-in version had no
   updater). Skipped when the last check was less
   than 24 hours ago, when `SPONSORSCAN_NO_UPDATE=1`, or when the command is
   `update` (which checks on its own terms) or `uninstall`. Otherwise it asks the
   GitHub API for `main`'s latest commit,
   with a 5-second timeout; offline or on any error, it stops quietly and the
   current copy runs. If the commit is newer than the installed one and is not
   the skipped commit, it downloads that commit into `app.next/`, and if
   `requirements.txt` changed it installs the new requirements into `.venv/`.
   Any failure deletes `app.next/` and leaves `app/` untouched.
2. **Swap** (the launcher, after Python exits). If `app.next/` is complete, it
   renames `app/` to `app.previous/` (replacing the older one) and `app.next/` to
   `app/`, records the new commit, and prints one line:
   `Updated SponsorScan to 9c1e2a7 (Nov 28).` The swap happens outside Python
   because Windows will not rename a folder whose files are open.

Then the requested command runs on the current code.

Commands:

- `sponsorscan update` checks now, regardless of the 24-hour window.
- `sponsorscan update --undo` swaps `app.previous/` back and records the undone
  commit as skipped, so the next daily check waits for a newer commit instead of
  reinstalling the bad one.
- `sponsorscan uninstall` removes PATH entries and the install folder, after
  asking whether to keep the data files (moved to `~/sponsorscan-data`).

Dependencies only ever get added to `.venv/` by an update; code from either side
of a swap runs on it. The GitHub API is called at most once a day per install,
well inside the unauthenticated limit of 60 requests an hour.

### 5. Website

In the private site repository:

- `dist/_redirects` sends `/install.sh` and `/install.ps1` to the raw files on
  `main` (HTTP 302).
- The setup section's command block becomes the two one-liners, keeping the
  copy button, and "Requires Python 3.10+ and Git" becomes "Requires only a
  terminal".

Shown for approval before it is pushed, and only after the installer is on
`main`.

### 6. Documentation

- `README.md`: Quick start leads with the one-liners, then `sponsorscan
  dashboard` from any terminal and automatic updates with `--undo`. The current
  clone-and-pip steps move to "Install from source".
- `docs/REFERENCE.md`: a section on the installed copy: the layout, updates and
  undo, uninstalling, `SPONSORSCAN_HOME`, `SPONSORSCAN_NO_UPDATE`,
  `SPONSORSCAN_SOURCE` and `SPONSORSCAN_NO_START`.
- `AGENTS.md`: Stage 1 offers the installer first.

## Testing

- **Unit tests, no network,** as for the rest of the suite: the 24-hour window;
  preparing `app.next/` from a zip built in the test; detecting a changed
  `requirements.txt`; a failed download or dependency install leaving `app/`
  and the recorded commit untouched; skipping the undone commit; the company
  list falling back to the shipped file and `discover` merging into it; full
  paths in "wrote" messages.
- **An install job in CI** (`.github/workflows/install.yml`) on Ubuntu, macOS
  and Windows: run `install.sh` or `install.ps1` with `SPONSORSCAN_SOURCE`
  pointing at the checkout and `SPONSORSCAN_NO_START=1`, then from another folder
  run `sponsorscan --help`, `sponsorscan doctor` and `sponsorscan update`. Once
  it has passed reliably, it joins `main`'s required checks.

## Delivery

One change per pull request, as CONTRIBUTING asks:

1. The code prerequisites: the company-list fallback (section 2) and full paths
   in "wrote" messages.
2. The installer, updater, launcher, CI install job and documentation, with this
   spec.
3. The website changes (section 5), after the second is merged.

## Risks

- **Running a downloaded script.** `curl | sh` and `irm | iex` are standard for
  developer tools, and the script is public and short. Some antivirus products
  flag `iex`; the README says so and links the script.
- **Networks that block `astral.sh` or GitHub downloads** (some campuses and
  employers). The installer names the blocked step; installing from source still
  works.
- **A bad merge reaches every install within a day.** `main` requires passing
  tests on three operating systems, and `update --undo` rolls back in one
  command and skips that commit.
- **PATH changes take effect in new terminals only.** The installer says so and
  opens the dashboard by its full path, so the first run does not depend on it.
