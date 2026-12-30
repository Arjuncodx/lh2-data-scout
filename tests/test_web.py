"""The web pages and the addresses for programs, on a real database."""

import json
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import llm, main, sheet, store, views, worker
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


def data_of(client, address):
    """The data inside a page, which React draws."""
    page = client.get(address).text
    return json.loads(re.search(r'id="data">(.*?)</script>', page, re.DOTALL)[1])


def test_the_dossier_shows_every_quote_with_its_link_and_page(client):
    assert "<title>Acme: Pursue |" in client.get("/company/1").text
    dossier = data_of(client, "/company/1")["dossier"]
    assert dossier["verdict"]["word"] == "Pursue" and dossier["score"] == 46
    facts = [f for q in dossier["questions"] for _, side in q["sides"] for f in side]
    assert [fact["quote"] for fact in facts] == [HOLDS, OWNS]
    assert facts[1]["link"].startswith("https://acme.com/terms#:~:text=We%20license")
    assert "Goodbye." in facts[0]["after"]
    assert "text" not in facts[0]  # The whole page would make this one slow.
    assert client.get("/company/1/home.jpg").content == b"jpeg"


def test_the_first_page_explains_the_work_with_a_real_sentence(client, database):
    example = data_of(client, "/")["example"]
    assert example["company"]["name"] == "Acme" and example["fact"]["quote"] in (HOLDS, OWNS)
    assert example["score"] == 46 and example["fact"]["link"].startswith("https://acme.com")
    database.execute("TRUNCATE companies CASCADE")
    assert data_of(client, "/")["example"] is None


def test_text_from_a_website_can_never_run_in_our_page(client):
    answer = client.get("/company/1")
    assert EVIL not in answer.text and "\\u003cscript\\u003ealert(1)" in answer.text
    assert "script-src 'self';" in answer.headers["content-security-policy"]


def test_companies_without_an_answer_have_a_page_too(client):
    assert data_of(client, "/company/2")["dossier"]["judgment"] == {}
    later = data_of(client, "/company/3")
    assert later["dossier"] is None and later["working"] and later["company"]["status"] == "Queued"
    missing = client.get("/company/99", follow_redirects=False)
    assert (missing.status_code, missing.headers["location"]) == (303, "/?message=missing")


def test_the_same_filters_work_for_people_and_programs(client):
    def names(query):
        return [company["name"] for company in client.get(f"/api/companies?{query}").json()]

    assert names("") == ["Acme", "Dead", "Later"]
    assert names("verdict=PURSUE&min_confidence=0.4&q=recordings") == ["Acme"]
    assert names("min_confidence=0.9") == []
    assert [c["name"] for c in data_of(client, "/")["companies"]] == names("")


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
    refused = data_of(client, "/company/1")["dossier"]["sources"][-1]
    assert refused["url"] == "http://192.168.1.1/" and refused["status"] != "ok"


def ask(client, question, **more):
    return client.post("/api/ask", json={"question": question} | more)


def written(answer="", general=""):
    return {
        "answer": answer, "general": general, "everything_answered": not general,
        "quotes": [], "next_questions": ["What else?"],
    }  # fmt: skip


def test_a_name_still_gives_the_verdict_when_every_ai_is_busy(client):
    reply = ask(client, "tell me about acme").json()
    assert reply["kind"] == "insights" and reply["company"]["verdict"] == "PURSUE"
    assert ask(client, "What is a licence?").json()["kind"] == "busy"


def test_the_chat_answers_and_remembers_the_company(client, clever_ai):
    clever_ai.answers["Written"] = written("It licenses recordings [5].")
    earlier = [{"question": "acme", "answer": "PURSUE."}]
    reply = ask(client, "Does it license data?", company=1, earlier=earlier).json()
    assert reply["text"] == "It licenses recordings [1]."
    (proof,) = reply["proof"]
    assert proof["quote"] == OWNS and proof["place"] == "Contract or terms: Acme"
    assert proof["link"].startswith("https://acme.com/terms#:~:text=")
    assert reply["company"]["name"] == "Acme" and reply["next_questions"] == ["What else?"]
    clever_ai.answers["Written"] = written(general="Paris.")
    reply = ask(client, "What is the capital of France?").json()
    assert (reply["text"], reply["general"], reply["company"]) == ("", "Paris.", None)
    # A company that still waits, and a comparison, get an answer too.
    assert ask(client, "Later").json()["general"] == "Paris."
    assert ask(client, "Compare Acme and Later").json()["company"] is None


def test_the_chat_is_limited_and_only_for_our_own_page(client, clever_ai, monkeypatch):
    clever_ai.answers["Written"] = written("Nobody knows.")
    monkeypatch.setattr(main, "QUESTIONS_PER_MINUTE", 1)
    assert ask(client, "Who is the chef?", company=1).json()["kind"] == "answer"
    assert ask(client, "Who is the chef?", company=1).json()["kind"] == "busy"
    assert ask(client, "x" * 1001).status_code == 422
    other = {"sec-fetch-site": "cross-site"}
    for address in ("/api/ask", "/api/metric", "/api/companies/1/laws"):
        assert client.post(address, json={"question": "a"}, headers=other).status_code == 403
    assert data_of(client, "/ask?company=1")["company"]["name"] == "Acme"


def test_the_laws_are_found_once_and_then_saved(client, clever_ai, database):
    database.execute("DELETE FROM places")
    clever_ai.answers["Found"] = {
        "company": {"country": "US", "source": 0, "quote": OWNS},
        "people": [{"country": "IN", "source": 0, "quote": "words that no page has at all"}],
        "kinds": [{"kind": "health", "source": 0, "quote": OWNS}],
    }
    laws = client.post("/api/companies/1/laws").json()
    assert laws["places"]["company"]["value"] == "US" and laws["places"]["people"] == []
    assert laws["rules"]["CN"][0]["effect"] == "stop"
    before = len(clever_ai.asked)
    assert client.post("/api/companies/1/laws").json() == laws
    assert data_of(client, "/company/1")["laws"] == laws and len(clever_ai.asked) == before
    assert client.post("/api/companies/3/laws").status_code == 404
    # Even if every AI is busy, the chat shows this list, because code makes it.
    clever_ai.answers["Written"] = llm.LLMUnavailable("busy")
    reply = ask(client, "Which laws matter in China?", company=1).json()
    assert "text" not in reply and reply["laws"]["goes_to"] == "China"
    assert reply["laws"]["rules"] == laws["rules"]["CN"]


def test_the_scorecard_shows_the_quote_behind_each_number(client, clever_ai):
    page = data_of(client, "/scores")
    acme = page["companies"][0]["scores"]
    finished = {company["id"] for company in page["companies"]}
    everyone = {company["id"]: company["name"] for company in client.get("/api/companies").json()}
    waiting = {company["id"]: company["name"] for company in page["waiting"]}
    assert waiting == {key: name for key, name in everyone.items() if key not in finished}
    assert waiting
    assert acme["data"]["score"] > 0 and acme["data"]["proof"][0]["quote"] == HOLDS
    assert acme["timing"]["score"] is None and acme["timing"]["answer"] == "No public proof"
    clever_ai.answers["Search"] = {
        "proof": [
            {"source": 0, "quote": OWNS, "direction": "for", "strength": "strong", "says": "Yes."},
            {"source": 0, "quote": "we invented this quote", "direction": "against",
             "strength": "strong", "says": "No."},
        ]
    }  # fmt: skip
    metric = {"company": 1, "name": "Partnership", "means": "It shares data."}
    answer = client.post("/api/metric", json=metric).json()
    assert answer["score"] == 10 and [p["quote"] for p in answer["proof"]] == [OWNS]
