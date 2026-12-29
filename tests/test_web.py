"""The web pages and the addresses for programs, on a real database."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import main, sheet, store, views, worker
from app.sync import run_sync
from tests.conftest import HOLDS, OWNS

EVIL = "<script>alert(1)</script>"


@pytest.fixture
def client(database, fake_sheet, web, clever_ai):
    web[0]["acme.com"][0].text = f"{EVIL} Welcome. {HOLDS}. Goodbye."
    fake_sheet.add("Acme", "acme.com")
    fake_sheet.add("Dead", "dead.com")
    run_sync("test")
    worker.work_once()
    worker.work_once()
    fake_sheet.add("Later", "later.com")
    run_sync("test")
    return TestClient(main.app, follow_redirects=False)


def test_the_dossier_shows_every_quote_with_its_link_and_page(client):
    page = client.get("/company/1").text
    assert "Pursue" in page and "46" in page
    assert page.count(HOLDS) >= 2  # Alone, and inside the saved page.
    assert OWNS in page and 'href="https://acme.com/terms#:~:text=We%20license' in page
    assert "Goodbye." in page
    assert client.get("/company/1/home.jpg").content == b"jpeg"


def test_text_from_a_website_can_never_run_in_our_page(client):
    answer = client.get("/company/1")
    assert EVIL not in answer.text and "&lt;script&gt;alert(1)" in answer.text
    assert "script-src 'self';" in answer.headers["content-security-policy"]


def test_companies_without_an_answer_have_a_page_too(client):
    assert "does not guess" in client.get("/company/2").text
    assert "Queued" in client.get("/company/3").text
    assert client.get("/company/99").status_code == 404


def test_the_same_filters_work_for_people_and_programs(client):
    def names(query):
        return [company["name"] for company in client.get(f"/api/companies?{query}").json()]

    assert names("") == ["Acme", "Dead", "Later"]
    assert names("verdict=PURSUE&min_confidence=0.4&q=recordings") == ["Acme"]
    assert names("min_confidence=0.9") == []
    page = client.get("/?verdict=PURSUE").text
    assert "Acme" in page and "Dead" not in page


def test_programs_get_the_full_evidence_but_no_page_text(client):
    company = client.get("/api/companies/1").json()
    assert [fact["quote"] for fact in company["facts"]] == [OWNS, HOLDS]
    assert company["sources"][0]["status"] == "ok" and "Goodbye" not in str(company)
    assert client.get("/api/runs").json()[0]["started_by"] == "test"


def test_the_run_button_works_only_every_two_minutes(client, database, monkeypatch):
    started = []
    monkeypatch.setattr(main, "start_worker", lambda left, _: started.append(left))
    assert client.post("/run").headers["location"] == "/?message=wait"
    database.execute("UPDATE runs SET started_at = now() - interval '3 minutes'")
    assert client.post("/run").headers["location"] == "/?message=started"
    assert started == [main.JOBS_PER_RUN]
    assert "Please wait" in client.get("/?message=wait").text


def test_a_link_opens_the_page_at_the_quote():
    long = "one two three four five six seven eight nine ten eleven well-known"
    assert views.link_to_quote("https://a.com/t", long).endswith(
        "#:~:text=one%20two%20three%20four%20five,eight%20nine%20ten%20eleven%20well%2Dknown"
    )
    assert views.link_to_quote("https://a.com/t.pdf", long) == "https://a.com/t.pdf"


def test_many_clicks_at_the_same_moment_start_one_run(client, database):
    database.execute("UPDATE runs SET started_at = now() - interval '3 minutes'")

    def click(_):
        with store.connect() as conn:
            return store.reserve_run(conn, "web page", 120)

    with ThreadPoolExecutor(6) as pool:
        assert sum(run is not None for run in pool.map(click, range(6))) == 1


def test_another_website_cannot_press_the_button(client, database):
    database.execute("UPDATE runs SET started_at = now() - interval '3 minutes'")
    answer = client.post("/run", headers={"Sec-Fetch-Site": "cross-site"})
    assert answer.status_code == 403


def test_a_broken_sheet_is_explained_without_its_error_text(client, database, monkeypatch):
    def broken():
        raise sheet.SheetError("internal words")

    monkeypatch.setattr(sheet, "read", broken)
    database.execute("UPDATE runs SET started_at = now() - interval '3 minutes'")
    assert client.post("/run").headers["location"] == "/?message=sheet"
    assert "did not answer" in client.get("/?message=sheet").text


def test_an_address_we_refused_is_not_a_link(client, database):
    database.execute(
        "INSERT INTO signals (job_id, kind, url, status, text, detail, source) "
        "SELECT job_id, 'privacy', 'http://192.168.1.1/', 'failed', '', '', '' FROM signals LIMIT 1"
    )
    page = client.get("/company/1").text
    assert "http://192.168.1.1/" in page and 'href="http://192.168.1.1/' not in page
