import hashlib
import hmac

import httpx
import pytest

from app import sheet


@pytest.fixture
def google(monkeypatch):
    """Answers each call with the next prepared reply and keeps what was sent."""
    monkeypatch.setenv("SHEET_SCRIPT_URL", "https://script.test/exec")
    monkeypatch.setenv("SHEET_SCRIPT_SECRET", "test-secret")
    monkeypatch.setattr(sheet.time, "sleep", lambda _: None)
    replies, sent = [], []

    def post(url, json, **options):
        assert options["follow_redirects"] and options["timeout"]
        sent.append(json)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, text=reply)

    monkeypatch.setattr(sheet.httpx, "post", post)
    return replies, sent


def test_requests_are_signed(google):
    replies, sent = google
    replies.append('{"ok": true, "rows": []}')
    assert sheet.read() == []
    signed_text = f"{sent[0]['timestamp']}.{sent[0]['payload']}".encode()
    expected = hmac.new(b"test-secret", signed_text, hashlib.sha256).hexdigest()
    assert sent[0]["signature"] == expected


def test_a_timeout_and_an_error_page_are_retried(google):
    replies, sent = google
    replies += [httpx.ReadTimeout("slow"), "<html>busy</html>", '{"ok": true, "rows": []}']
    assert sheet.read() == []
    assert len(sent) == 3


def test_it_gives_up_after_three_tries_without_leaking_the_address(google):
    replies, sent = google
    replies += [httpx.ConnectError("https://script.test/exec failed")] * 3
    with pytest.raises(sheet.SheetError) as error:
        sheet.read()
    assert len(sent) == 3
    assert "script.test" not in str(error.value)


def test_a_wrong_secret_is_not_retried(google):
    replies, sent = google
    replies.append('{"ok": false, "error": "unauthorized"}')
    with pytest.raises(sheet.SheetError, match="unauthorized"):
        sheet.read()
    assert len(sent) == 1


def test_large_writes_are_sent_in_parts(google, monkeypatch):
    replies, sent = google
    monkeypatch.setattr(sheet, "ROWS_PER_WRITE", 2)
    replies += ['{"ok": true, "written": ["a", "b"]}', '{"ok": true, "written": []}']
    written = sheet.write({name: {"Status": "Queued"} for name in "abc"})
    assert written == {"a", "b"}
    assert len(sent) == 2
