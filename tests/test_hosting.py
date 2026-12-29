import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db, main
from app.main import app, judge_disconnect
from scripts.check_hosting import Host

TOKEN = "test-only-token"
GOOD = {"Authorization": f"Bearer {TOKEN}"}
RUN = "/test/disconnect/00000000-0000-0000-0000-000000000001"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("HOSTING_TEST_TOKEN", TOKEN)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(main, "test_calls", 0)
    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/test/browser"),
        ("GET", "/test/long"),
        ("GET", "/test/cold"),
        ("GET", RUN),
        ("POST", RUN),
    ],
)
@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}]
)
def test_every_test_endpoint_needs_the_token(client, method, path, headers):
    assert client.request(method, path, headers=headers).status_code == 401


def test_endpoints_stay_locked_when_no_token_is_configured(client, monkeypatch):
    monkeypatch.setenv("HOSTING_TEST_TOKEN", "")
    assert client.get("/test/long", headers={"Authorization": "Bearer "}).status_code == 503


def test_long_request_runs_for_the_time_asked(client):
    body = client.get("/test/long?seconds=1", headers=GOOD).json()
    assert body["ok"] and body["ran_seconds"] >= 1


def test_long_request_cannot_exceed_vercels_limit(client):
    assert client.get("/test/long?seconds=9999", headers=GOOD).status_code == 422


def test_browser_only_opens_the_listed_sites(client):
    response = client.get("/test/browser?site=http://169.254.169.254", headers=GOOD)
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("run", "ok", "result"),
    [
        (None, False, "never started"),
        ((20, None), False, "stopped before finishing"),
        ((20, 20.3), True, "kept running"),
        ((20, 34.0), False, "was paused, then finished late"),
    ],
)
def test_disconnect_verdicts(run, ok, result):
    verdict = judge_disconnect(run)
    assert (verdict["ok"], verdict["result"]) == (ok, result)


@pytest.mark.parametrize(
    ("calls_before", "awake_for", "ok"), [(0, 2.0, True), (0, 900.0, False), (1, 2.0, False)]
)
def test_cold_check_needs_a_cold_app_and_a_sleeping_database(
    client, monkeypatch, calls_before, awake_for, ok
):
    async def fake_timing():
        return 0.6, awake_for

    monkeypatch.setattr(db, "time_connection", fake_timing)
    monkeypatch.setattr(main, "test_calls", calls_before)
    assert client.get("/test/cold", headers=GOOD).json()["ok"] is ok


def test_database_errors_do_not_leak_connection_details(client, monkeypatch):
    async def fail():
        raise psycopg.OperationalError("could not reach user:hunter2@secret-host")

    monkeypatch.setattr(db, "time_connection", fail)
    response = client.get("/test/cold", headers=GOOD)
    assert response.status_code == 503
    assert response.json() == {"ok": False, "error": "OperationalError"}


def test_missing_database_url_is_reported(client):
    assert client.get("/test/cold", headers=GOOD).status_code == 503


def test_token_is_never_sent_over_plain_http():
    with pytest.raises(SystemExit):
        Host("http://example.com", TOKEN)
