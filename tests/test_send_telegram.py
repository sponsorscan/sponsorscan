"""Telegram alerts, with Telegram replaced by a fake. Nothing touches the network."""

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "send_telegram", REPO / "scripts" / "send_telegram.py")
telegram = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(telegram)

TOKEN = "123456:secret-token-value"


class FakeTelegram:
    """Records calls and answers like the Bot API."""

    def __init__(self, errors=None, updates=None):
        self.calls, self.errors, self.updates = [], errors or {}, updates or []

    def __call__(self, token, method, payload=None, attempts=3):
        self.calls.append((method, payload or {}))
        if method in self.errors:
            raise telegram.TelegramError(telegram.explain(method, *self.errors[method]))
        return {"getMe": {"username": "sponsorscan_bot"},
                "getChat": {"first_name": "Alex"},
                "getUpdates": self.updates}.get(method, {"message_id": 1})


@pytest.fixture
def fake(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(telegram, "call", fake)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    return fake


def write_csv(path, rows):
    fields = ["company", "title", "location", "url", "resume_fit_score", "lca_certified"]
    lines = [",".join(fields)] + [",".join(str(row.get(f, "")) for f in fields) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_no_new_jobs_sends_nothing_and_succeeds(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("NEW_JOBS_CSV", str(write_csv(tmp_path / "new.csv", [])))
    assert telegram.main([]) == 0
    assert fake.calls == []


def test_new_jobs_go_out_as_one_message_with_open_buttons(fake, tmp_path, monkeypatch, capsys):
    rows = [{"company": "Benchling", "title": "Research Engineer", "location": "San Francisco",
             "url": "https://jobs.example/1", "resume_fit_score": "62", "lca_certified": "14"},
            {"company": "Ramp", "title": "Engineer <Platform>", "url": "javascript:alert(1)"}]
    monkeypatch.setenv("NEW_JOBS_CSV", str(write_csv(tmp_path / "new.csv", rows)))
    monkeypatch.setenv("SPONSORSCAN_DB", str(tmp_path / "absent.db"))
    assert telegram.main([]) == 0
    (method, payload), = fake.calls
    assert method == "sendMessage" and payload["chat_id"] == "42"
    text = payload["text"]
    assert "2 new job matches" in text and "14 certified H-1B filings" in text
    assert '<a href="https://jobs.example/1">Research Engineer</a>' in text
    # Job text is escaped, and a non-web link is never made clickable.
    assert "Engineer &lt;Platform&gt;" in text and "javascript:" not in text
    assert payload["reply_markup"]["inline_keyboard"] == [
        [{"text": "Open: Benchling", "url": "https://jobs.example/1"}]]
    assert TOKEN not in capsys.readouterr().out


def test_long_digests_split_under_the_length_limit():
    rows = [{"company": "C" * 40, "title": "T" * 200, "url": "https://x.example/" + "p" * 300}] * 15
    messages = telegram.build_messages(rows, "Alex", "48", [])
    assert len(messages) > 1
    assert all(len(message) <= telegram.MAX_MESSAGE for message in messages)


def test_check_confirms_token_and_chat_without_sending(fake, capsys):
    assert telegram.main(["--check"]) == 0
    assert [method for method, _ in fake.calls] == ["getMe", "getChat"]
    assert "Nothing was sent" in capsys.readouterr().out


def test_find_chat_prints_ids_from_recent_messages(monkeypatch, capsys):
    updates = [{"message": {"chat": {"id": 987654, "first_name": "Alex"}}}]
    monkeypatch.setattr(telegram, "call", FakeTelegram(updates=updates))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert telegram.main(["--find-chat"]) == 0
    assert "TELEGRAM_CHAT_ID=987654  (Alex)" in capsys.readouterr().out


@pytest.mark.parametrize("method,error,advice", [
    ("getMe", (401, "Unauthorized"), "@BotFather"),
    ("getChat", (400, "Bad Request: chat not found"), "--find-chat"),
])
def test_failures_say_what_to_do(monkeypatch, capsys, method, error, advice):
    monkeypatch.setattr(telegram, "call", FakeTelegram(errors={method: error}))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert telegram.main(["--check"]) == 1
    err = capsys.readouterr().err
    assert advice in err and TOKEN not in err


def test_missing_token_is_a_clear_failure(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert telegram.main(["--check"]) == 1
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_safe_link_rejects_malformed_and_oversized_urls():
    assert telegram.safe_link("https://") == ""
    assert telegram.safe_link("https://jobs.example/a b") == ""
    assert telegram.safe_link("https://jobs.example/" + "a" * 2100) == ""
    assert telegram.safe_link("https://jobs.example/ok") == "https://jobs.example/ok"


def test_one_malformed_url_does_not_stop_the_alert():
    rows = [{"company": "Bad", "title": "Broken link", "url": "https://[bad/job"},
            {"company": "Good", "title": "SWE", "url": "https://jobs.example/1"}]
    message = "\n".join(telegram.build_messages(rows, "Me", "48", []))
    assert "<b>Broken link</b>" in message and "[bad" not in message
    assert 'href="https://jobs.example/1"' in message


def test_single_huge_job_block_stays_under_telegram_limit():
    rows = [{
        "company": "A" * 500,
        "title": "B" * 2000,
        "location": "City, ST; " * 500,
        "url": "https://jobs.example/" + "p" * 1800,
    }]
    messages = telegram.build_messages(rows, "N" * 500, "48", [])
    assert all(len(m) <= telegram.MAX_MESSAGE for m in messages)


def test_call_redacts_token_on_network_error_and_retries_429(monkeypatch):
    import requests

    monkeypatch.setattr(telegram.time, "sleep", lambda _s: None)

    def fail_net(url, **_kw):
        raise requests.ConnectionError(f"failed connecting to {url}")

    monkeypatch.setattr(requests, "post", fail_net)
    with pytest.raises(telegram.TelegramError) as exc:
        telegram.call(TOKEN, "getMe", attempts=2)
    assert TOKEN not in str(exc.value)

    class FakeResp:
        def __init__(self, status_code, body):
            self.status_code, self._body = status_code, body

        def json(self):
            return self._body

    responses = iter([
        FakeResp(429, {"ok": False, "parameters": {"retry_after": "2"}, "description": "Too Many"}),
        FakeResp(502, {"ok": False, "description": "Bad Gateway"}),
        FakeResp(200, {"ok": True, "result": {"username": "sponsorscan_bot"}}),
    ])
    monkeypatch.setattr(requests, "post", lambda _url, **_kw: next(responses))
    assert telegram.call(TOKEN, "getMe", attempts=3) == {"username": "sponsorscan_bot"}


def test_call_handles_non_numeric_retry_after_and_invalid_token(monkeypatch):
    import requests

    with pytest.raises(telegram.TelegramError) as bad:
        telegram.call("bad/token?x=1", "getMe")
    assert "bad/token" not in str(bad.value)

    class FakeResp:
        status_code = 429

        def json(self):
            return {"ok": False, "parameters": {"retry_after": "soon"}, "description": "slow down"}

    monkeypatch.setattr(requests, "post", lambda _url, **_kw: FakeResp())
    with pytest.raises(telegram.TelegramError, match="slow down"):
        telegram.call(TOKEN, "getMe", attempts=2)


def test_corrupt_database_does_not_crash_telegram_load_failures(tmp_path):
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"corrupt")
    assert telegram.load_failures(bad_db) == []


def test_test_mode_sends_one_short_message(fake, capsys):
    assert telegram.main(["--test"]) == 0
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == "sendMessage"
    assert "Sent a test message" in capsys.readouterr().out
