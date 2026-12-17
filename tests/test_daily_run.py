"""`sponsorscan run`: the whole daily pipeline in one command.

Each step runs as its own process; the tests stand a recorder in for that
layer and check what each step is given and what a failure stops. Nothing
here touches the network.
"""
import io
import json
from pathlib import Path

import pytest
import requests

import daily_run
import sponsorscan as ss

REPO = Path(__file__).resolve().parent.parent
POINTER = "https://example.com/lca-latest/lca.json"


def _profile(tmp_path, example="opt_profile.example.json", name="me.json"):
    profile = json.loads((REPO / "profiles" / example).read_text(encoding="utf-8"))
    profile["output_files"] = {"all_matches": "all.csv", "new_matches": "new.csv",
                               "state": ".me_state.json"}
    profile["report_hours"] = 72
    path = tmp_path / name
    path.write_text(json.dumps(profile), encoding="utf-8")
    return path


def _db(monkeypatch, tmp_path, *sources):
    """A real sponsorscan database whose LCA quarters came from `sources`."""
    db = tmp_path / "t.db"
    monkeypatch.setattr(ss, "DB_PATH", str(db))
    con = ss.connect()
    for quarter, source in enumerate(sources, start=1):
        con.execute("INSERT INTO lca_quarters VALUES (2026, ?, ?, '2026-11-29 12:00')",
                    (quarter, source))
    con.commit()
    con.close()
    return db


def _pointer(monkeypatch, built):
    """Serve the published table's lca.json, built on `built`."""
    def get(url, **kwargs):
        assert url == POINTER
        r = requests.Response()
        r.status_code = 200
        r.raw = io.BytesIO(json.dumps({"built": built, "file": "lca.ndjson.gz"}).encode())
        return r
    monkeypatch.setattr(requests, "get", get)


def _no_network(monkeypatch):
    def get(url, **kwargs):
        raise AssertionError(f"no request expected, got {url}")
    monkeypatch.setattr(requests, "get", get)


class Steps:
    """Stands in for running each step's process: records it, answers a code."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    def __call__(self, argv, env):
        self.calls.append((argv, env))
        return 1 if any(word in " ".join(map(str, argv)) for word in self.fail) else 0

    def ran(self, word):
        return [(argv, env) for argv, env in self.calls if word in " ".join(map(str, argv))]


def _run(profile, db, steps, env=None):
    return daily_run.run(profile, db_path=db, code_dir=REPO, pointer_url=POINTER,
                         headers={}, env=env or {}, run_step=steps)


def _status(results):
    return {r.step: r.status for r in results}


TELEGRAM = {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1"}
EMAIL = {"GMAIL_ADDRESS": "me@gmail.com", "GMAIL_APP_PASSWORD": "p",
         "NOTIFICATION_EMAIL": "me@example.com"}


# --------------------------------------------------------- choosing the profile

def test_an_explicit_profile_wins(tmp_path):
    mine = _profile(tmp_path)
    (tmp_path / ".sponsorscan-dashboard").mkdir()
    _profile(tmp_path / ".sponsorscan-dashboard", name="profile.json")
    assert daily_run.pick_profile(str(mine), root=tmp_path) == mine


def test_the_dashboards_profile_comes_next(tmp_path):
    (tmp_path / ".sponsorscan-dashboard").mkdir()
    dash = _profile(tmp_path / ".sponsorscan-dashboard", name="profile.json")
    (tmp_path / "profiles").mkdir()
    _profile(tmp_path / "profiles", name="other.json")
    assert daily_run.pick_profile(None, root=tmp_path) == dash


def test_the_only_profile_in_profiles_is_used(tmp_path):
    (tmp_path / "profiles").mkdir()
    mine = _profile(tmp_path / "profiles", name="casey.json")
    _profile(tmp_path / "profiles", name="opt_profile.example.json")
    assert daily_run.pick_profile(None, root=tmp_path) == mine


def test_several_profiles_have_to_be_chosen_between(tmp_path):
    (tmp_path / "profiles").mkdir()
    _profile(tmp_path / "profiles", name="casey.json")
    _profile(tmp_path / "profiles", name="sam.json")
    with pytest.raises(SystemExit, match="casey.json.*sam.json"):
        daily_run.pick_profile(None, root=tmp_path)


def test_no_profile_points_to_setup(tmp_path):
    with pytest.raises(SystemExit, match="setup"):
        daily_run.pick_profile(None, root=tmp_path)


# ------------------------------------------------------------- employer data

def test_a_newer_published_table_is_loaded(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "prebuilt 2026-11-29")
    _pointer(monkeypatch, "2027-02-20")
    steps = Steps()
    _run(_profile(tmp_path), db, steps)
    (argv, _), = steps.ran("load-lca")
    assert argv[-2:] == ["--prebuilt", "--replace"]


def test_a_current_table_is_left_alone(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "prebuilt 2026-11-29")
    _pointer(monkeypatch, "2026-11-29")
    steps = Steps()
    results = _run(_profile(tmp_path), db, steps)
    assert steps.ran("load-lca") == []
    assert _status(results)["employer data"] == "skipped"


def test_an_empty_database_gets_the_table(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    _no_network(monkeypatch)  # nothing to compare: load it
    steps = Steps()
    _run(_profile(tmp_path), db, steps)
    assert len(steps.ran("load-lca")) == 1


def test_data_loaded_from_dol_files_is_left_alone(monkeypatch, tmp_path):
    # Someone who loaded DOL's files by hand chose them over the published table.
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    _no_network(monkeypatch)
    steps = Steps()
    _run(_profile(tmp_path), db, steps)
    assert steps.ran("load-lca") == []


def test_an_unreachable_table_keeps_the_data_and_the_run_going(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "prebuilt 2026-11-29")

    def offline(url, **kwargs):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(requests, "get", offline)
    steps = Steps()
    results = _run(_profile(tmp_path), db, steps)
    assert steps.ran("load-lca") == []
    assert _status(results)["employer data"] == "skipped"
    assert len(steps.ran("sponsor_daily_report.py")) == 1


def test_a_citizen_profile_needs_no_employer_data(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    _no_network(monkeypatch)
    steps = Steps()
    results = _run(_profile(tmp_path, "citizen_profile.example.json"), db, steps)
    assert steps.ran("load-lca") == []
    assert "employer data" not in _status(results)


# ------------------------------------------------------- report and alerts

def test_the_report_and_the_alerts_share_the_profiles_file_names(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    profile = _profile(tmp_path)
    steps = Steps()
    _run(profile, db, steps, env=dict(TELEGRAM))
    (report, _), = steps.ran("sponsor_daily_report.py")
    assert report[report.index("--profile") + 1] == str(profile)
    assert report[report.index("--out") + 1] == "all.csv"
    assert report[report.index("--new-out") + 1] == "new.csv"
    (_, env), = steps.ran("send_telegram.py")
    assert env["NEW_JOBS_CSV"] == "new.csv"
    assert env["ALL_MATCHES_CSV"] == "all.csv"
    assert env["REPORT_HOURS"] == "72"
    assert env["SPONSORSCAN_DB"] == str(db)
    assert env["TELEGRAM_BOT_TOKEN"] == "t"


def test_alerts_without_their_settings_are_skipped(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    steps = Steps()
    results = _run(_profile(tmp_path), db, steps,
                   env={"GMAIL_ADDRESS": "me@gmail.com"})  # email half set up
    for script in ("send_job_email.py", "send_telegram.py", "update_google_sheet.py"):
        assert steps.ran(script) == []
    status = _status(results)
    assert (status["email"], status["telegram"], status["sheets"]) == ("skipped",) * 3
    assert not daily_run.failed(results)


def test_a_failed_alert_lets_the_others_run(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    steps = Steps(fail=("send_job_email.py",))
    results = _run(_profile(tmp_path), db, steps, env={**EMAIL, **TELEGRAM})
    assert len(steps.ran("send_telegram.py")) == 1
    status = _status(results)
    assert (status["email"], status["telegram"]) == ("failed", "done")
    assert daily_run.failed(results)


@pytest.mark.parametrize("broken", ["fetch-jobs", "sponsor_daily_report.py"])
def test_a_failed_data_step_sends_no_alerts(monkeypatch, tmp_path, broken):
    # Alerts from a stale or missing report would mislead.
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    steps = Steps(fail=(broken,))
    results = _run(_profile(tmp_path), db, steps, env=dict(TELEGRAM))
    assert steps.ran("send_telegram.py") == []
    assert daily_run.failed(results)


def test_failed_lca_load_on_empty_db_stops_before_jobs_and_alerts(monkeypatch, tmp_path):
    db = tmp_path / "empty.db"
    steps = Steps(fail=("load-lca",))
    results = _run(_profile(tmp_path), db, steps, env=dict(TELEGRAM))
    status = _status(results)
    assert status["employer data"] == "failed"
    assert status["alerts"] == "skipped"
    assert steps.ran("fetch-jobs") == []
    assert steps.ran("send_telegram.py") == []


def test_daily_run_scopes_alert_secrets_to_each_alert_script(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path, "LCA_Disclosure_Data_FY2026_Q4.xlsx")
    steps = Steps()
    _run(_profile(tmp_path), db, steps, env={**EMAIL, **TELEGRAM})
    (_, fetch_env), = steps.ran("fetch-jobs")
    assert "GMAIL_APP_PASSWORD" not in fetch_env
    assert "TELEGRAM_BOT_TOKEN" not in fetch_env
    (_, email_env), = steps.ran("send_job_email.py")
    assert email_env["GMAIL_APP_PASSWORD"] == "p"
    assert "TELEGRAM_BOT_TOKEN" not in email_env
    (_, tg_env), = steps.ran("send_telegram.py")
    assert tg_env["TELEGRAM_BOT_TOKEN"] == "t"
    assert "GMAIL_APP_PASSWORD" not in tg_env
