"""The alert settings that `sponsorscan secrets` saves and `sponsorscan run` reads.

A variable set in one terminal is gone in the next, so typing the Gmail App
Password before every run is the alternative. Instead they are saved once in
secrets.env, beside the database and profiles: in ~/.sponsorscan for the
installed copy, or the repository folder for a clone, where .gitignore keeps it
out of commits. It holds plain KEY=value lines and is readable by its owner
only: mode 600, or on Windows an ACL with no entries inherited from the folder.

A variable set in the environment wins over the file, so GitHub Actions secrets
and one-off overrides behave as they always have.

Environment variables:
    SPONSORSCAN_SECRETS   where the file is (default: secrets.env in the
                          current folder)
"""
from __future__ import annotations

import getpass
import os
import re
import subprocess
from pathlib import Path

# (variable, what to ask for, typed without echo)
FIELDS = (
    ("GMAIL_ADDRESS", "Gmail address that sends the alerts", False),
    ("GMAIL_APP_PASSWORD", "Gmail App Password, 16 letters (docs/EMAIL_SETUP.md)", True),
    ("NOTIFICATION_EMAIL", "Address that receives the alerts", False),
    ("TELEGRAM_BOT_TOKEN", "Telegram bot token from @BotFather (docs/TELEGRAM_SETUP.md)", True),
    ("TELEGRAM_CHAT_ID", "Telegram chat ID (send_telegram.py --find-chat prints it)", False),
    ("GOOGLE_SERVICE_ACCOUNT_JSON", "Path to the Google service-account key file", False),
    ("GOOGLE_SPREADSHEET_ID", "Google Sheet ID or its full URL", False),
)

# Each alert, the script under scripts/ that sends it, and the settings it needs.
ALERTS = {
    "email": ("send_job_email.py",
              ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "NOTIFICATION_EMAIL")),
    "telegram": ("send_telegram.py", ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")),
    "sheets": ("update_google_sheet.py",
               ("GOOGLE_SERVICE_ACCOUNT_JSON", "GOOGLE_SPREADSHEET_ID")),
}

HEADER = ("# SponsorScan alert settings, written by `sponsorscan secrets`.\n"
          "# Readable by you only. Do not share this file or commit it.\n")


def default_path() -> Path:
    return Path(os.environ.get("SPONSORSCAN_SECRETS") or "secrets.env")


def load(path=None) -> dict:
    """The saved settings, or {} when nothing has been saved."""
    path = Path(path) if path else default_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = (part.strip() for part in line.split("=", 1))
            if key and value:
                values[key] = value
    return values


def environment(base=None, path=None) -> dict:
    """`base` (os.environ by default) with saved settings where it has none.

    An empty variable counts as unset, as GitHub Actions passes a missing
    secret as an empty string.
    """
    env = dict(os.environ if base is None else base)
    for key, value in load(path).items():
        if not env.get(key):
            env[key] = value
    return env


def save(values, path=None) -> Path:
    """Write `values`, readable by their owner only, replacing the file whole."""
    path = Path(path) if path else default_path()
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    # Created owner-only, and on Windows narrowed before anything is written, so
    # the secrets are never in a file someone else can open.
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        if os.name == "nt":
            _owner_only(temporary)
        known = [name for name, _, _ in FIELDS]
        order = [k for k in known if k in values] + sorted(set(values) - set(known))
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fd = None
            fh.write(HEADER + "".join(f"{key}={values[key]}\n" for key in order))
        os.replace(temporary, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    return path


def _owner_only(path):
    """Drop the ACL entries a new file inherits on Windows, keeping only its owner."""
    user = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    who = f"{domain}\\{user}" if domain else user
    result = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:F"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise OSError(f"Could not make {path} readable by {who} only: "
                      f"{(result.stdout or result.stderr).strip()}")


def alerts(values) -> dict:
    """Each alert as ("on" | "partial" | "off", the settings it still lacks)."""
    status = {}
    for name, (_script, keys) in ALERTS.items():
        missing = [key for key in keys if not values.get(key)]
        status[name] = ("on" if not missing else
                        "off" if len(missing) == len(keys) else "partial", missing)
    return status


def app_password(text) -> str | None:
    """A Gmail App Password without Google's display spaces, or None if `text`
    is not one: Google issues them as exactly 16 letters."""
    letters = "".join(text.split())
    return letters if len(letters) == 16 and letters.isascii() and letters.isalpha() else None


def _without_key_codes(text):
    """Python's getpass on Windows keeps an arrow, Home, Insert or Delete key
    as "\\xe0" or "\\x00" followed by the key's letter; none belong in a setting."""
    return re.sub("[\x00\xe0].", "", text, flags=re.DOTALL)


def ask_values(current, ask=input, ask_hidden=getpass.getpass) -> dict:
    """Ask for each setting; a blank answer keeps what was saved."""
    values = dict(current)
    for key, label, hidden in FIELDS:
        shown = ("saved" if key in current else "") if hidden else current.get(key, "")
        prompt = f"{label}\n  {key}{f' [{shown}]' if shown else ''}: "
        while True:
            answer = (ask_hidden if hidden else ask)(prompt)
            answer = (_without_key_codes(answer) if hidden else answer).strip()
            if answer and key == "GMAIL_APP_PASSWORD":
                if app_password(answer) is None:
                    print("  That is not an App Password, which is 16 letters. Paste it "
                          "again, or press Enter to keep what was there.")
                    continue
                answer = app_password(answer)
            break
        if answer:
            values[key] = answer
    return values
