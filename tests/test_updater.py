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
    monkeypatch.setattr(updater, "latest_release", lambda: None)
    monkeypatch.setattr(updater, "latest_commit", lambda: OLD)
    assert updater.main(["check", "--force"]) == 0
    assert "up to date" in capsys.readouterr().out


def test_verify_sha256_accepts_match_and_rejects_mismatch():
    import hashlib

    blob = tarball({"sponsorscan.py": "v1.2.0\n"})
    digest = hashlib.sha256(blob).hexdigest()
    manifest = f"{digest}  sponsorscan-v1.2.0.tar.gz\n"
    updater.verify_sha256(blob, manifest, "sponsorscan-v1.2.0.tar.gz")

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        updater.verify_sha256(blob + b"x", manifest, "sponsorscan-v1.2.0.tar.gz")
    with pytest.raises(ValueError, match="does not contain"):
        updater.verify_sha256(blob, manifest, "other.tar.gz")


def test_check_prefers_verified_tagged_release_and_rejects_tampered_archive(home, monkeypatch):
    import hashlib

    archive = tarball({"sponsorscan.py": "release\n", "requirements.txt": "requests\n"}, top="sponsorscan-v1.2.0")
    digest = hashlib.sha256(archive).hexdigest()
    release = {
        "version": "v1.2.0",
        "tarball_name": "sponsorscan-v1.2.0.tar.gz",
        "tarball_url": "https://github.com/sponsorscan/sponsorscan/releases/download/v1.2.0/sponsorscan-v1.2.0.tar.gz",
        "checksums_url": "https://github.com/sponsorscan/sponsorscan/releases/download/v1.2.0/SHA256SUMS",
    }

    def fake_get(url, headers, timeout, max_bytes):
        if url.endswith("SHA256SUMS"):
            return f"{digest}  sponsorscan-v1.2.0.tar.gz\n".encode()
        return archive

    monkeypatch.setattr(updater, "_https_get", fake_get)
    status, ver = updater.check(home, force=True, fetch_release=lambda: release, install=lambda h, r: None)
    assert (status, ver) == ("prepared", "v1.2.0")
    assert (home / "app.next" / updater.COMMIT).read_text(encoding="utf-8").strip() == "v1.2.0"

    # Tampered archive fails verification and cleans app.next.
    (home / "app.next" / updater.COMMIT).write_text("stale\n", encoding="utf-8")
    monkeypatch.setattr(
        updater, "_https_get",
        lambda url, *a: (f"{'0' * 64}  sponsorscan-v1.2.0.tar.gz\n".encode()
                         if url.endswith("SHA256SUMS") else archive),
    )
    status2, ver2 = updater.check(home, force=True, fetch_release=lambda: release, install=lambda h, r: None)
    assert (status2, ver2) == ("failed", None)
    assert not (home / "app.next").exists()


def test_skip_and_up_to_date_remove_stale_app_next(home):
    nxt = home / "app.next"
    nxt.mkdir()
    (nxt / updater.COMMIT).write_text(NEW + "\n", encoding="utf-8")
    updater.skip(home, NEW)
    assert not nxt.exists()

    nxt.mkdir()
    (nxt / updater.COMMIT).write_text(NEW + "\n", encoding="utf-8")
    assert updater.check(home, force=True, fetch=lambda: OLD) == ("up to date", OLD)
    assert not nxt.exists()


def test_https_only_redirect_handler_refuses_http_downgrade():
    handler = updater._HttpsOnlyRedirectHandler()
    req = urllib.request.Request("https://github.com/sponsorscan/sponsorscan")
    with pytest.raises(urllib.error.URLError, match="non-HTTPS"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://evil.example/code.tar.gz")


def test_refresh_bin_updates_updater_and_launcher(home):
    import os
    (home / "bin").mkdir(exist_ok=True)
    (home / "app" / "updater.py").write_text("# new updater\n", encoding="utf-8")
    (home / "app" / "installer").mkdir(parents=True, exist_ok=True)
    (home / "app" / "installer" / "sponsorscan.sh").write_text("#!/bin/sh\n# new sh\n", encoding="utf-8")
    (home / "app" / "installer" / "sponsorscan.cmd").write_text("@echo off\nrem new cmd\n", encoding="utf-8")

    updater.refresh_bin(home)
    assert (home / "bin" / "updater.py").read_text(encoding="utf-8") == "# new updater\n"
    if os.name == "nt":
        assert b"\r\n" in (home / "bin" / "sponsorscan.cmd").read_bytes()
    else:
        assert "# new sh" in (home / "bin" / "sponsorscan").read_text(encoding="utf-8")


def test_corrupt_state_and_file_at_keep_data_dest_do_not_crash(home):
    (home / updater.STATE).write_text("[1, 2, 3]", encoding="utf-8")
    assert updater.load_state(home) == {}
    assert updater.due({"last_check": "not-a-number"}, 1000.0) is True

    (home / "sponsorscan.db").write_text("db", encoding="utf-8")
    blocker = home.parent / f"file-blocker-{home.name}"
    blocker.write_text("regular file", encoding="utf-8")
    moved = updater.keep_data(home, blocker)
    assert moved != blocker and (moved / "sponsorscan.db").exists()


def test_installer_scripts_avoid_quoting_and_path_hazards():
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    cmd = (repo / "installer" / "sponsorscan.cmd").read_text(encoding="utf-8")
    assert "'%SPONSORSCAN_HOME%" not in cmd
    assert "$env:SPONSORSCAN_HOME" in cmd
    assert "SPONSORSCAN_CALLER_CWD" in cmd

    sh = (repo / "install.sh").read_text(encoding="utf-8")
    assert "fish_add_path '%s'" in sh
    assert "uv-install.sh" in sh

    ps1 = (repo / "install.ps1").read_text(encoding="utf-8")
    assert "System32\\tar.exe" in ps1
    assert "SHA256SUMS" in ps1
