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


def test_uninstall_does_not_keep_the_saved_passwords(home):
    # secrets.env holds a Gmail App Password and a bot token; it goes with the
    # install folder instead of outliving sponsorscan in the kept data.
    (home / "sponsorscan.db").write_text("db")
    (home / "secrets.env").write_text("GMAIL_APP_PASSWORD=x\n")
    dest = updater.keep_data(home, home.parent / f"kept-{home.name}")
    assert sorted(p.name for p in dest.iterdir()) == ["sponsorscan.db"]


def test_update_command_says_when_already_current(home, monkeypatch, capsys):
    monkeypatch.setenv("SPONSORSCAN_HOME", str(home))
    monkeypatch.setattr(updater, "latest_commit", lambda: OLD)
    assert updater.main(["check", "--force"]) == 0
    assert "up to date" in capsys.readouterr().out


def test_windows_uninstall_reads_home_from_env_not_quoted_interpolation():
    from pathlib import Path

    cmd = (Path(__file__).resolve().parent.parent / "installer" / "sponsorscan.cmd").read_text(
        encoding="utf-8"
    )
    assert "'%SPONSORSCAN_HOME%" not in cmd
    assert "$env:SPONSORSCAN_HOME" in cmd
