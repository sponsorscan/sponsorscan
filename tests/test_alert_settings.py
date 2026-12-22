"""The alert settings file that `sponsorscan secrets` writes and `run` reads.

It holds a Gmail App Password and a Telegram bot token, so it must be readable
by its owner only, and a value set in the terminal must still win over it so
GitHub Actions and one-off overrides keep working.
"""
import os
import subprocess
import sys

import pytest

import alert_settings


def test_saved_values_read_back_as_typed(tmp_path):
    path = tmp_path / "secrets.env"
    values = {"GMAIL_ADDRESS": "me@gmail.com", "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop",
              "TELEGRAM_CHAT_ID": "-1001234"}
    alert_settings.save(values, path)
    assert alert_settings.load(path) == values


def test_a_missing_file_reads_as_nothing(tmp_path):
    assert alert_settings.load(tmp_path / "secrets.env") == {}


def test_a_terminal_variable_wins_over_the_file(tmp_path):
    path = tmp_path / "secrets.env"
    alert_settings.save({"TELEGRAM_BOT_TOKEN": "saved", "TELEGRAM_CHAT_ID": "1"}, path)
    env = alert_settings.environment({"TELEGRAM_BOT_TOKEN": "typed", "PATH": "x"}, path)
    assert env["TELEGRAM_BOT_TOKEN"] == "typed"
    assert env["TELEGRAM_CHAT_ID"] == "1"
    assert env["PATH"] == "x"


def test_an_empty_terminal_variable_does_not_hide_a_saved_one(tmp_path):
    # GitHub Actions passes a missing secret as an empty string.
    path = tmp_path / "secrets.env"
    alert_settings.save({"TELEGRAM_CHAT_ID": "1"}, path)
    assert alert_settings.environment({"TELEGRAM_CHAT_ID": ""}, path)["TELEGRAM_CHAT_ID"] == "1"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_the_file_is_readable_by_its_owner_only(tmp_path):
    path = tmp_path / "secrets.env"
    alert_settings.save({"GMAIL_APP_PASSWORD": "x"}, path)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(os.name != "nt", reason="Windows ACLs")
def test_the_file_inherits_no_access_from_its_folder(tmp_path):
    # On Windows a new file takes its folder's ACL, which can include other
    # users; the saved file must carry only its own entry for the owner.
    path = tmp_path / "secrets.env"
    alert_settings.save({"GMAIL_APP_PASSWORD": "x"}, path)
    acl = subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout
    assert "(I)" not in acl
    for group in ("Everyone", "BUILTIN\\Users", "Authenticated Users"):
        assert group not in acl


def test_each_alert_is_on_only_when_all_its_settings_are_there():
    status = alert_settings.alerts({
        "TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1",
        "GMAIL_ADDRESS": "me@gmail.com", "GMAIL_APP_PASSWORD": "p"})
    assert status["telegram"] == ("on", [])
    assert status["email"] == ("partial", ["NOTIFICATION_EMAIL"])
    assert status["sheets"] == ("off", ["GOOGLE_SERVICE_ACCOUNT_JSON", "GOOGLE_SPREADSHEET_ID"])


def test_asking_keeps_blank_answers_and_hides_the_secrets():
    shown, hidden = [], []

    def ask(prompt):
        shown.append(prompt)
        return "new@example.com" if "NOTIFICATION_EMAIL" in prompt else ""

    def ask_hidden(prompt):
        hidden.append(prompt)
        return "fresh-token" if "TELEGRAM_BOT_TOKEN" in prompt else ""

    values = alert_settings.ask_values(
        {"GMAIL_APP_PASSWORD": "kept", "NOTIFICATION_EMAIL": "old@example.com"},
        ask, ask_hidden)
    assert values["GMAIL_APP_PASSWORD"] == "kept"
    assert values["NOTIFICATION_EMAIL"] == "new@example.com"
    assert values["TELEGRAM_BOT_TOKEN"] == "fresh-token"
    assert "GMAIL_ADDRESS" not in values  # never set, left blank
    # The password and the token are typed where nothing echoes them.
    assert any("GMAIL_APP_PASSWORD" in p for p in hidden)
    assert any("TELEGRAM_BOT_TOKEN" in p for p in hidden)
    assert not any("GMAIL_APP_PASSWORD" in p or "TELEGRAM_BOT_TOKEN" in p for p in shown)


def test_a_special_key_in_a_hidden_answer_is_dropped():
    # Python's getpass on Windows keeps an arrow, Home, Insert or Delete key as
    # "\xe0" or "\x00" and the key's letter, so one stray key ruined a password.
    answers = iter(["\xe0Rabcd efgh ijkl mnop", "\x00Kbot:token"])
    values = alert_settings.ask_values({}, ask=lambda prompt: "",
                                       ask_hidden=lambda prompt: next(answers))
    assert values["GMAIL_APP_PASSWORD"] == "abcdefghijklmnop"
    assert values["TELEGRAM_BOT_TOKEN"] == "bot:token"


def test_an_app_password_that_is_not_16_letters_is_asked_for_again(capsys):
    answers = iter(["abc", "abcd efgh ijkl mnop", ""])
    values = alert_settings.ask_values({}, ask=lambda prompt: "",
                                       ask_hidden=lambda prompt: next(answers))
    assert values["GMAIL_APP_PASSWORD"] == "abcdefghijklmnop"
    assert "16 letters" in capsys.readouterr().out


def test_doctor_reads_the_saved_settings(tmp_path, monkeypatch):
    # doctor's alert checks must see what `run` will use, not only the terminal.
    from pathlib import Path
    path = tmp_path / "secrets.env"
    alert_settings.save({"TELEGRAM_BOT_TOKEN": "t"}, path)
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SPONSORSCAN_SECRETS", str(path))
    repo = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, str(repo / "sponsorscan.py"), "doctor",
         "--profile", str(repo / "profiles" / "opt_profile.example.json")],
        capture_output=True, text=True, cwd=str(tmp_path))
    assert "TELEGRAM_BOT_TOKEN is set but TELEGRAM_CHAT_ID is not" in result.stdout + result.stderr


def test_save_rejects_newlines_and_invalid_keys(tmp_path):
    path = tmp_path / "secrets.env"
    with pytest.raises(ValueError, match="line breaks"):
        alert_settings.save({"GOOGLE_SERVICE_ACCOUNT_JSON": "a\nPYTHONSTARTUP=evil.py"}, path)
    with pytest.raises(ValueError, match="line breaks"):
        alert_settings.save({"GMAIL_ADDRESS": "a\rb"}, path)
    with pytest.raises(ValueError, match="Invalid setting name"):
        alert_settings.save({"BAD KEY": "x"}, path)
    assert not path.exists()


def test_environment_ignores_unexpected_keys_in_secrets_file(tmp_path):
    path = tmp_path / "secrets.env"
    path.write_text(
        "TELEGRAM_CHAT_ID=42\nSMTP_HOST=mail.example.com\nPYTHONSTARTUP=/tmp/evil.py\nPATH=/evil\n",
        encoding="utf-8",
    )
    env = alert_settings.environment({"PATH": "/usr/bin"}, path)
    assert env["TELEGRAM_CHAT_ID"] == "42"
    assert env["SMTP_HOST"] == "mail.example.com"
    assert "PYTHONSTARTUP" not in env
    assert env["PATH"] == "/usr/bin"


def test_sheet_tab_names_in_the_file_reach_the_sheets_script(tmp_path):
    path = tmp_path / "secrets.env"
    names = {"ALL_MATCHES_SHEET": "Everything", "NEW_JOBS_SHEET": "Today"}
    alert_settings.save(names, path)
    assert alert_settings.environment({}, path) == names


def test_whitespace_only_terminal_variable_uses_saved_value(tmp_path):
    path = tmp_path / "secrets.env"
    alert_settings.save({"TELEGRAM_CHAT_ID": "99"}, path)
    assert alert_settings.environment({"TELEGRAM_CHAT_ID": "   "}, path)["TELEGRAM_CHAT_ID"] == "99"


def test_quoted_paths_are_unquoted_on_load_and_ask(tmp_path):
    path = tmp_path / "nested" / "secrets.env"
    alert_settings.save({"GOOGLE_SERVICE_ACCOUNT_JSON": r'"C:\keys\sa.json"'}, path)
    assert alert_settings.load(path)["GOOGLE_SERVICE_ACCOUNT_JSON"] == r"C:\keys\sa.json"

    values = alert_settings.ask_values(
        {},
        ask=lambda p: r'"C:\keys\sa.json"' if "GOOGLE_SERVICE_ACCOUNT_JSON" in p else "",
        ask_hidden=lambda _p: "",
    )
    assert values["GOOGLE_SERVICE_ACCOUNT_JSON"] == r"C:\keys\sa.json"


def test_an_account_name_python_cannot_decode_still_gives_the_sid(monkeypatch):
    # "\x81" is "ü" in the console's code page, and invalid in UTF-8 and cp1252.
    run = subprocess.run
    script = r"""import sys; sys.stdout.buffer.write(b'"PC\\J\x81rgen","S-1-5-21-7"')"""
    monkeypatch.setattr(alert_settings.subprocess, "run",
                        lambda _cmd, **kw: run([sys.executable, "-c", script], **kw))
    assert alert_settings._windows_owner_principal() == "*S-1-5-21-7"


def test_windows_system_exe_resolves_inside_system32(monkeypatch):
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    resolved = alert_settings._windows_system_exe("icacls.exe")
    assert resolved.lower().endswith(("system32\\icacls.exe", "system32/icacls.exe"))
