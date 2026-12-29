import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import access, main, report, sync

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def client(monkeypatch):
    class Keys:
        def get_signing_key_from_jwt(self, _):
            return type("Found", (), {"key": KEY.public_key()})

    monkeypatch.setenv("SHEET_SCRIPT_SECRET", "secret")
    monkeypatch.setenv("SYNC_TOKEN", "good")
    monkeypatch.setattr(access, "github_keys", Keys)
    started = []
    monkeypatch.setattr(
        sync, "run_sync", lambda who, run_id=None: started.append(who) or {"more": False}
    )
    client = TestClient(main.app)
    client.started = started
    return client


def github_token(key=KEY, **changes):
    claims = {
        "iss": access.GITHUB,
        "aud": report.app_url(),
        "exp": time.time() + 60,
        "repository": access.TRUSTED_REPOSITORY,
        "ref": "refs/heads/main",
        "event_name": "schedule",
    }
    return jwt.encode(claims | changes, key, "RS256")


def sync_with(client, token):
    return client.post("/api/sync", headers={"Authorization": f"Bearer {token}"}).status_code


def test_our_github_workflow_needs_no_password(client):
    assert sync_with(client, github_token()) == 200
    assert sync_with(client, github_token(event_name="workflow_dispatch")) == 200
    assert client.started == ["schedule", "by hand on GitHub"]


@pytest.mark.parametrize(
    "token",
    [
        github_token(repository="somebody/else"),
        github_token(ref="refs/heads/their-branch"),
        github_token(aud="https://other.app"),
        github_token(iss="https://evil.test"),
        github_token(exp=time.time() - 60),
        github_token(key=OTHER_KEY),
        jwt.encode({"repository": access.TRUSTED_REPOSITORY}, "", "none"),
        "wrong",
        "",
    ],
)
def test_every_other_token_is_refused(client, token):
    assert (sync_with(client, token), client.started) == (401, [])


def test_a_signed_edit_starts_a_sync(client):
    body = access.sign(json.dumps({"action": "sync"}))
    assert client.post("/api/sheet-edit", json=body).status_code == 200
    body = access.sign(json.dumps({"action": "clock"}))
    assert client.post("/api/sheet-edit", json=body).status_code == 200
    assert client.started == ["sheet edit", "sheet clock"]


@pytest.mark.parametrize(
    "change",
    [
        {"signature": "0" * 64},
        {"payload": "{}"},
        {"timestamp": 1},
        {"timestamp": "x"},
        {"signature": None},
    ],
)
def test_a_changed_or_unsigned_edit_is_refused(client, change):
    body = access.sign(json.dumps({"action": "sync"})) | change
    assert client.post("/api/sheet-edit", json=body).status_code == 401
    assert client.post("/api/sheet-edit", json={}).status_code == 401
    assert client.started == []


def test_an_old_signed_edit_is_refused(client, monkeypatch):
    now = time.time()
    monkeypatch.setattr(access.time, "time", lambda: now - 301)
    body = access.sign("{}")
    monkeypatch.setattr(access.time, "time", lambda: now)
    assert client.post("/api/sheet-edit", json=body).status_code == 401
