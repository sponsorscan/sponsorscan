"""Failed boards reach the notification email, which is the only place most
users look. A wrong slug would otherwise disappear without a trace."""

import importlib.util
import smtplib
import sqlite3
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "send_job_email", REPO / "scripts" / "send_job_email.py")
email = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(email)

ROW = {"company": "Stripe", "title": "Software Engineer", "url": "https://x"}
FAILURES = [("lever/plaid", "404 Client Error")]


def test_failures_are_read_from_the_database(tmp_path):
    db = tmp_path / "s.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE fetch_failures (board TEXT, error TEXT, failed_at TEXT)")
    con.execute("INSERT INTO fetch_failures VALUES ('lever/plaid', '404 Client Error', 'x')")
    con.commit()
    con.close()
    assert email.load_failures(db) == FAILURES


def test_missing_database_or_table_means_no_failures(tmp_path):
    assert email.load_failures(tmp_path / "absent.db") == []
    db = tmp_path / "empty.db"
    sqlite3.connect(db).close()
    assert email.load_failures(db) == []


def test_failed_boards_appear_in_both_bodies():
    text = email.build_plain_text([ROW], "Me", "48", FAILURES)
    page = email.build_html([ROW], "Me", "48", FAILURES)
    for body in (text, page):
        assert "lever/plaid" in body
        assert "404 Client Error" in body


RATE_LIMITED = [("workday/intel/wd1/External",
                 "429 Client Error: Too Many Requests for url: https://intel.wd1.myworkdayjobs.com")]


def _bodies(failures):
    return (email.build_plain_text([ROW], "Me", "48", failures),
            email.build_html([ROW], "Me", "48", failures))


def test_a_missing_board_points_at_its_slug():
    for body in _bodies(FAILURES):
        assert "slug" in body


def test_a_rate_limited_board_is_not_blamed_on_its_slug():
    for body in _bodies(RATE_LIMITED):
        assert "slug" not in body
        assert "slow down" in body


def test_no_failure_section_when_every_board_answered():
    assert "failed" not in email.build_plain_text([ROW], "Me", "48").lower()
    assert "failed" not in email.build_html([ROW], "Me", "48").lower()


# --------------------------------------------------------- setting it up

def test_app_password_pasted_with_googles_spaces_still_works():
    assert email.normalize_app_password(" abcd efgh ijkl mnop ") == "abcdefghijklmnop"


def test_rejected_login_explains_the_app_password():
    exc = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    message = email.explain_smtp_error(exc, "me@gmail.com")
    assert "me@gmail.com" in message
    assert "apppasswords" in message


def _credentials(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setenv("NOTIFICATION_EMAIL", "you@example.com")


def test_a_password_that_is_not_16_letters_is_explained_before_logging_in(
        monkeypatch, capsys):
    # A stray key code in front of it made smtplib fail with "'ascii' codec
    # can't encode character", which says nothing about what to fix.
    _credentials(monkeypatch)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "\xe0Rabcd efgh ijkl mnop")
    logins = []
    monkeypatch.setattr(email, "verify_login", lambda *args: logins.append(args))
    assert email.main(["--check"]) == 1
    err = capsys.readouterr().err
    assert "16 letters" in err
    assert "abcdefghijklmnop" not in err  # never print the password
    assert logins == []


def test_check_logs_in_without_sending(monkeypatch, capsys):
    _credentials(monkeypatch)
    logins, sent = [], []
    monkeypatch.setattr(email, "verify_login",
                        lambda sender, password, host, port: logins.append(password))
    monkeypatch.setattr(email, "send_email", lambda **kw: sent.append(kw))

    assert email.main(["--check"]) == 0
    assert logins == ["abcdefghijklmnop"]
    assert sent == []
    assert "Nothing was sent" in capsys.readouterr().out


def test_check_explains_a_rejected_login(monkeypatch, capsys):
    _credentials(monkeypatch)

    def reject(*_args):
        raise smtplib.SMTPAuthenticationError(535, b"BadCredentials")

    monkeypatch.setattr(email, "verify_login", reject)
    assert email.main(["--check"]) == 1
    assert "App Password" in capsys.readouterr().err


def test_missing_variable_points_at_the_guide(monkeypatch, capsys):
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    assert email.main(["--check"]) == 1
    assert "docs/EMAIL_SETUP.md" in capsys.readouterr().err


def test_unsafe_url_schemes_are_stripped_from_email_bodies():
    rows = [
        {"company": "Evil", "title": "XSS", "url": "javascript:alert(1)"},
        {"company": "Share", "title": "SMB", "url": "file://attacker/share/doc"},
        {"company": "Good", "title": "SWE", "url": "https://jobs.example/1"},
    ]
    text = email.build_plain_text(rows, "Me", "48")
    page = email.build_html(rows, "Me", "48")
    assert "javascript:" not in page and "javascript:" not in text
    assert "file://" not in page and "file://" not in text
    assert 'href="https://jobs.example/1"' in page


def test_one_malformed_url_does_not_stop_the_email():
    rows = [{"company": "Bad", "title": "Broken link", "url": "https://[bad/job"}, ROW]
    text = email.build_plain_text(rows, "Me", "48")
    page = email.build_html(rows, "Me", "48")
    for body in (text, page):
        assert "Broken link" in body and "Stripe" in body
        assert "[bad" not in body


def test_custom_smtp_host_and_port_587_uses_starttls_and_skips_gmail_password_rule(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "bot@example.org")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "non-gmail-p@ss-123!")
    monkeypatch.setenv("NOTIFICATION_EMAIL", "you@example.org")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.org")
    monkeypatch.setenv("SMTP_PORT", "587")

    events = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=30):
            events.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            events.append(("ehlo",))

        def starttls(self, context=None):
            events.append(("starttls", context is not None))

        def login(self, user, pwd):
            events.append(("login", user, pwd))

    monkeypatch.setattr(email.smtplib, "SMTP", FakeSMTP)
    assert email.main(["--check"]) == 0
    assert ("connect", "smtp.example.org", 587) in events
    assert ("starttls", True) in events
    assert ("login", "bot@example.org", "non-gmail-p@ss-123!") in events


def test_oversized_csv_attachment_is_skipped(tmp_path, monkeypatch):
    from email.message import EmailMessage

    csv_path = tmp_path / "big.csv"
    csv_path.write_text("company,title\nStripe,SWE\n", encoding="utf-8")
    monkeypatch.setattr(email, "MAX_ATTACHMENT_BYTES", 5)
    msg = EmailMessage()
    msg.set_content("digest")
    assert email.attach_csv(msg, csv_path) is False
    assert list(msg.iter_attachments()) == []


def test_an_email_without_its_csv_does_not_claim_an_attachment(tmp_path, monkeypatch):
    _credentials(monkeypatch)
    csv_path = tmp_path / "jobs.csv"
    csv_path.write_text("company,title,url\n" + "Stripe,SWE,https://jobs.example/1\n"
                        * (email.MAX_INLINE_JOBS + 2), encoding="utf-8")
    monkeypatch.setenv("NEW_JOBS_CSV", str(csv_path))
    monkeypatch.setenv("SPONSORSCAN_DB", str(tmp_path / "absent.db"))
    sent = []
    monkeypatch.setattr(email, "send_email", lambda **kw: sent.append(kw))

    assert email.main([]) == 0
    monkeypatch.setattr(email, "MAX_ATTACHMENT_BYTES", 5)
    assert email.main([]) == 0
    for body in ("plain_text", "html_text"):
        assert "2 additional matches are included in the attached CSV" in sent[0][body]
        assert "attached CSV" not in sent[1][body]
        assert "too large to attach" in sent[1][body]


def test_corrupt_database_does_not_crash_load_failures(tmp_path):
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database")
    assert email.load_failures(bad_db) == []


def test_main_sends_email_and_skips_when_csv_empty(monkeypatch, tmp_path, capsys):
    _credentials(monkeypatch)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_PORT", raising=False)
    monkeypatch.setenv("SPONSORSCAN_DB", str(tmp_path / "absent.db"))

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("company,title,url\n", encoding="utf-8")
    monkeypatch.setenv("NEW_JOBS_CSV", str(empty_csv))
    sent = []
    monkeypatch.setattr(email, "send_email", lambda **kw: sent.append(kw))
    assert email.main([]) == 0
    assert sent == []

    jobs_csv = tmp_path / "jobs.csv"
    jobs_csv.write_text("company,title,url\nStripe,SWE,https://jobs.example/1\n", encoding="utf-8")
    monkeypatch.setenv("NEW_JOBS_CSV", str(jobs_csv))
    assert email.main([]) == 0
    assert len(sent) == 1
    assert "Stripe" in sent[0]["plain_text"]
    assert "Sent 1 new job match" in capsys.readouterr().out
