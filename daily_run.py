"""`sponsorscan run`: refresh the data, build the report and send the alerts.

By hand this is a terminal full of commands whose file names must match the
profile's, with the Gmail App Password typed in again each time. `run` does the
same steps in order, each as its own process, as on GitHub Actions:

1. the employer table, for a profile that needs sponsorship, when a newer one
   has been published than the one loaded;
2. fetch-jobs;
3. the report, writing the profile's output files;
4. each alert whose settings are saved (see alert_settings.py), pointed at
   those files.

A failed data step stops the run before any alert, since alerts from a stale
or missing report would mislead. A failed alert does not stop the others.

The caller passes the database path, the code folder and the table's address,
so this module never imports sponsorscan.py back.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections import namedtuple
from contextlib import closing
from pathlib import Path

import requests

import alert_settings
from profile_loader import load_profile, needs_sponsorship

Result = namedtuple("Result", "step status detail")  # status: done, skipped, failed

DASHBOARD_PROFILE = Path(".sponsorscan-dashboard") / "profile.json"


def pick_profile(explicit=None, root=Path(".")) -> Path:
    """The profile to run: --profile, else the dashboard's, else the only one."""
    if explicit:
        return Path(explicit)
    root = Path(root)
    if (root / DASHBOARD_PROFILE).exists():
        return root / DASHBOARD_PROFILE
    found = sorted(p for p in (root / "profiles").glob("*.json")
                   if not p.name.endswith(".example.json"))
    if len(found) == 1:
        return found[0]
    if found:
        raise SystemExit(
            f"There are several profiles: {', '.join(p.name for p in found)}. Choose one:\n"
            f"  python sponsorscan.py run --profile {found[0].as_posix()}")
    raise SystemExit("No profile yet. Create one with `python sponsorscan.py setup` or in "
                     "the dashboard, then run again.")


def _loaded_sources(db_path):
    """Where each loaded LCA quarter came from: a DOL file, or "prebuilt <date>"."""
    if not Path(db_path).exists():
        return set()
    try:
        with closing(sqlite3.connect(db_path)) as con:
            return {row[0] for row in con.execute("SELECT source FROM lca_quarters")}
    except sqlite3.Error:  # a database from before quarters were tracked
        return set()


def employer_table_due(db_path, pointer_url, headers):
    """(whether to load the published table, why), comparing build dates.

    Data loaded from DOL's own files was chosen over the table, so it is left
    alone; reloading it is the user's call.
    """
    sources = _loaded_sources(db_path)
    if not sources:
        return True, "no employer data loaded yet"
    built = {s.partition(" ")[2] for s in sources if s.split(" ", 1)[0] == "prebuilt"}
    if len(built) < len(sources):
        return False, "loaded from DOL files, so left as it is"
    try:
        r = requests.get(pointer_url, headers=headers, timeout=30)
        r.raise_for_status()
        published = r.json()["built"]
    except (requests.RequestException, ValueError, KeyError) as exc:
        return False, f"could not check for a newer table ({exc}), so kept the loaded one"
    if built == {published}:
        return False, f"up to date (built {published})"
    return True, f"a newer table was published (built {published})"


def _run_step(argv, env):
    return subprocess.run(argv, env=env).returncode


def run(profile_path, db_path, code_dir, pointer_url, headers, env, run_step=None):
    """Every step for one profile, in order; returns a Result for each."""
    run_step = run_step or _run_step
    code_dir, python = Path(code_dir), sys.executable
    profile = load_profile(profile_path)
    files = profile.get("output_files") or {}
    # The report's own defaults, named here so the alerts get the same files.
    all_csv = files.get("all_matches") or "matches_48h.csv"
    new_csv = files.get("new_matches") or "new_jobs_48h.csv"
    hours = f"{float(profile.get('report_hours', 48)):g}"
    env = {**env, "SPONSORSCAN_DB": str(db_path), "ALL_MATCHES_CSV": all_csv,
           "NEW_JOBS_CSV": new_csv, "REPORT_HOURS": hours,
           "SPONSORSCAN_PROFILE_NAME": env.get("SPONSORSCAN_PROFILE_NAME")
           or profile.get("name", "")}
    env.setdefault("ALL_MATCHES_SHEET", f"All Matches {hours}h")
    env.setdefault("NEW_JOBS_SHEET", f"New Jobs {hours}h")
    results = []

    def step(name, argv):
        print(f"\n== {name} ==", flush=True)
        code = run_step([str(part) for part in argv], env)
        results.append(Result(name, "done", "") if code == 0 else
                       Result(name, "failed", f"exited with code {code}"))
        return code == 0

    if needs_sponsorship(profile):
        due, why = employer_table_due(db_path, pointer_url, headers)
        if due:
            # A failed load leaves the database as it was, so the run goes on.
            step("employer data", [python, code_dir / "sponsorscan.py",
                                   "load-lca", "--prebuilt", "--replace"])
        else:
            results.append(Result("employer data", "skipped", why))

    for name, argv in (
            ("jobs", [python, code_dir / "sponsorscan.py", "fetch-jobs", "--replace"]),
            ("report", [python, code_dir / "sponsor_daily_report.py", "--profile",
                        profile_path, "--out", all_csv, "--new-out", new_csv])):
        if not step(name, argv):
            results.append(Result("alerts", "skipped", f"not sent, since the {name} step failed"))
            return results

    for name, (state, missing) in alert_settings.alerts(env).items():
        if state == "on":
            step(name, [python, code_dir / "scripts" / alert_settings.ALERTS[name][0]])
        elif state == "partial":
            results.append(Result(name, "skipped", f"missing {', '.join(missing)}; "
                                  "save it with `python sponsorscan.py secrets`"))
        else:
            results.append(Result(name, "skipped", "not set up"))
    return results


def failed(results) -> bool:
    return any(r.status == "failed" for r in results)


def summary(results) -> str:
    width = max(len(r.step) for r in results)
    lines = ["", "Summary:"]
    lines += [f"  {r.step:<{width}}  {r.status}{f': {r.detail}' if r.detail else ''}"
              for r in results]
    return "\n".join(lines)
