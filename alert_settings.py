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
import secrets
import subprocess
from pathlib import Path

# Valid environment variable names allowed in secrets.env.
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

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

# Settings that environment() will copy from secrets.env into subprocesses.
# Keeping this allowlisted stops a tampered file from setting PATH, PYTHONSTARTUP,
# or proxy variables for child commands.
ALLOWED_ENV_KEYS = frozenset(name for name, _, _ in FIELDS) | frozenset({
    "SMTP_HOST",
    "SMTP_PORT",
    "EMAIL_SUBJECT_PREFIX",
    "ALL_MATCHES_SHEET",
    "NEW_JOBS_SHEET",
})

HEADER = ("# sponsorscan alert settings, written by `sponsorscan secrets`.\n"
          "# Readable by you only. Do not share this file or commit it.\n")


def _unquote(value: str) -> str:
    """Strip one pair of matching outer quotes, such as Windows 'Copy as path'."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def _validate_entry(key: str, value: str) -> tuple[str, str]:
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        raise ValueError(f"Invalid setting name: {key!r}")
    if not isinstance(value, str):
        raise ValueError(f"Setting {key!r} must be a string")
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError(
            f"Setting {key} cannot contain line breaks. Pass a file path for "
            "multi-line keys such as GOOGLE_SERVICE_ACCOUNT_JSON."
        )
    return key, value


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
            value = _unquote(value)
            if key and value and _KEY_RE.fullmatch(key):
                values[key] = value
    return values


def environment(base=None, path=None) -> dict:
    """`base` (os.environ by default) with saved settings where it has none.

    An empty or whitespace-only variable counts as unset, as GitHub Actions
    passes a missing secret as an empty string.
    """
    env = dict(os.environ if base is None else base)
    for key, value in load(path).items():
        if key in ALLOWED_ENV_KEYS and not (env.get(key) or "").strip():
            env[key] = value
    return env


def save(values, path=None) -> Path:
    """Write `values`, readable by their owner only, replacing the file whole."""
    validated = {}
    for key, value in values.items():
        k, v = _validate_entry(key, value)
        validated[k] = v

    path = Path(path) if path else default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Random temp name avoids concurrent-save collisions and prevents another
    # local user from pre-opening a predictable filename on Windows before the
    # ACL is narrowed.
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    # Created owner-only, and on Windows narrowed before anything is written, so
    # the secrets are never in a file someone else can open.
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        if os.name == "nt":
            _owner_only(temporary)
        known = [name for name, _, _ in FIELDS]
        order = [k for k in known if k in validated] + sorted(set(validated) - set(known))
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fd = None
            fh.write(HEADER + "".join(f"{key}={validated[key]}\n" for key in order))
        os.replace(temporary, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    return path


def _windows_system_exe(name: str) -> str:
    """Resolve a Windows system utility under System32 so CWD cannot shadow it."""
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    return str(Path(system_root) / "System32" / name)


def _windows_owner_principal() -> str:
    """Current user's SID (*S-1-...) when available, else DOMAIN\\USER."""
    # These tools print names in the console's code page, which Python may not be
    # able to decode. Only the ASCII SID is needed, so other bytes are replaced.
    try:
        res = subprocess.run(
            [_windows_system_exe("whoami.exe"), "/user", "/fo", "csv", "/nh"],
            capture_output=True, text=True, errors="replace", timeout=10,
        )
        if res.returncode == 0 and res.stdout.strip():
            # Output is `"DOMAIN\user","S-1-5-21-..."`
            parts = [p.strip().strip('"') for p in res.stdout.strip().split(",")]
            if len(parts) >= 2 and parts[-1].startswith("S-1-"):
                return f"*{parts[-1]}"
    except (OSError, subprocess.SubprocessError):
        pass  # fall back to the account name below
    user = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{user}" if domain else user


def _owner_only(path):
    """Drop the ACL entries a new file inherits on Windows, keeping only its owner."""
    who = _windows_owner_principal()
    result = subprocess.run(
        [_windows_system_exe("icacls.exe"), str(path), "/inheritance:r", "/grant:r", f"{who}:F"],
        capture_output=True, text=True, errors="replace",
    )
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
            answer = (_without_key_codes(answer) if hidden else _unquote(answer.strip())).strip()
            if answer and any(ch in answer for ch in ("\n", "\r", "\x00")):
                print("  A setting cannot span multiple lines. Paste a single line "
                      "(or a file path for GOOGLE_SERVICE_ACCOUNT_JSON).")
                continue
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
