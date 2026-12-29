import pytest
from fastapi.testclient import TestClient

from app import access, collect, llm, lookup, main, worker
from app.evidence import Signal
from app.sync import run_sync

HOLDS = "Our clinics have recorded 1.2 million consultations since 2011"
OWNS = "We license our de-identified recordings to approved research partners"


@pytest.fixture
def web(monkeypatch):
    """The pages each website shows. An exception means that reading it crashes."""
    sites: dict[str, list[Signal] | Exception] = {}
    visits: list[str] = []

    async def fake_collect(name, domain):
        visits.append(domain)
        if isinstance(sites[domain], Exception):
            raise sites[domain]
        return collect.Findings("A clinic group.", sites[domain])

    monkeypatch.setattr(collect, "collect", fake_collect)
    sites["acme.com"] = [
        Signal("website", "https://acme.com/", "ok", HOLDS, screenshot=b"jpeg"),
        Signal("terms", "https://acme.com/terms", "ok", OWNS),
        Signal("news", "", "empty"),
    ]
    sites["dead.com"] = [Signal("website", "https://dead.com/", "failed", detail="no such site")]
    return sites, visits


@pytest.fixture
def clever_ai(saved_ai):
    def fact(quote, question):
        return {
            "document": 0, "question": question, "direction": "for", "strength": "strong",
            "asset": "own_operations", "origin": "own_operations", "event_date": None,
            "quote": quote, "claim": f"about {question}",
        }  # fmt: skip

    saved_ai.answers |= {
        "FoundFacts": {"facts": [fact(HOLDS, "data"), fact(OWNS, "rights")]},
        "Doubts": {"doubts": []},
        "Judgment": {
            "verdict": "PURSUE",
            "what_they_have": "It owns recordings.",
            "who_can_license_it": "It can.",
            "recommendation": "Write to them.",
            "ai_training": {"answer": "not stated", "facts": []},
            "reasons": [{"text": "It owns them", "facts": [1, 2]}],
            "data_assets": [],
            "licensing_route": [1, 2],
            "follow_up_question": "Which recordings?",
            "would_change_my_mind": [],
            "environment": {"answer": "no", "reason": "No software.", "facts": [1]},
        },
    }
    return saved_ai


def work(*companies, sheet):
    rows = [sheet.add(*company) for company in companies]
    run_sync("test")
    results = [worker.work_once() for _ in companies]
    return rows, results


def test_a_row_becomes_a_verdict_with_proof(database, fake_sheet, web, clever_ai):
    (row,), (result,) = work(("Acme", "acme.com"), sheet=fake_sheet)
    assert result == {"state": "done", "company": "Acme", "more": False}
    assert (row["Status"], row["Verdict"], row["Confidence"]) == ("Done", "PURSUE", "46%")
    assert HOLDS in row["Evidence"] and "https://acme.com/terms" in row["Evidence"]
    assert row["Follow-up question"] == "Which recordings?"
    assert row["Environment fit"] == "No: No software."
    assert row["Dossier link"].endswith("/company/1")
    # The quote about data is only on one page, so the copy given for the other page was dropped.
    assert database.execute("SELECT count(*) FROM facts").fetchone() == (2,)
    assert database.execute("SELECT report->'extracted' FROM verdicts").fetchone() == (4,)
    assert fake_sheet.history["1"][4:8] == ["1", "1", "1", "0"]  # rows, queued, done, failed
    assert run_sync("test")["written"] == 0


def test_a_dead_site_does_not_affect_its_neighbours(database, fake_sheet, web, clever_ai):
    sites, _ = web
    sites["crash.com"] = RuntimeError("browser died")
    names = ("Acme", "acme.com"), ("Dead", "dead.com"), ("Crash", "crash.com")
    rows, results = work(*names, sheet=fake_sheet)
    assert [result["state"] for result in results] == ["done", "done", "failed"]
    assert rows[0]["Verdict"] == "PURSUE"
    assert rows[1]["Verdict"] == "INSUFFICIENT EVIDENCE"
    assert rows[1]["Status"] == "Done, but the website did not open"
    assert rows[2]["Verdict"] == ""
    while worker.work_once()["state"] == "failed":
        pass
    assert rows[2]["Status"] == "Failed: RuntimeError"


def test_an_ai_limit_keeps_the_pages_and_costs_no_attempt(database, fake_sheet, web, clever_ai):
    good = dict(clever_ai.answers)
    clever_ai.answers["Judgment"] = llm.LLMUnavailable("limit")
    (row,), (result,) = work(("Acme", "acme.com"), sheet=fake_sheet)
    assert (result["state"], result["more"]) == ("waiting", False)
    assert row["Status"] == "Waiting for the AI limit"
    assert database.execute("SELECT attempts, status FROM jobs").fetchone() == (0, "queued")
    clever_ai.answers.update(good)
    database.execute("UPDATE jobs SET wait_until = now()")
    assert worker.work_once()["state"] == "done"
    assert (row["Verdict"], web[1]) == ("PURSUE", ["acme.com"])


def test_unchanged_evidence_keeps_the_verdict_and_asks_no_ai(database, fake_sheet, web, clever_ai):
    work(("Acme", "acme.com"), sheet=fake_sheet)
    clever_ai.asked.clear()
    database.execute("UPDATE jobs SET created_at = now() - interval '8 days'")
    run_sync("test")
    assert worker.work_once()["state"] == "done"
    assert clever_ai.asked == []
    assert database.execute("SELECT count(*) FROM verdicts").fetchone() == (1,)


def test_a_name_only_row_finds_its_website_or_says_it_needs_one(
    database, fake_sheet, web, clever_ai, monkeypatch
):
    async def find(name):
        return {"Acme": "acme.com"}.get(name)

    monkeypatch.setattr(lookup, "find_website", find)
    rows, _ = work(("Acme",), ("Unknown Ltd",), sheet=fake_sheet)
    assert [row["Status"] for row in rows] == ["Done", "NEEDS WEBSITE"]


def test_two_names_for_one_website_become_one_company(
    database, fake_sheet, web, clever_ai, monkeypatch
):
    async def find(name):
        return "acme.com"

    monkeypatch.setattr(lookup, "find_website", find)
    rows, _ = work(("Acme", "acme.com"), ("Acme Clinics",), sheet=fake_sheet)
    assert [row["Verdict"] for row in rows] == ["PURSUE", "PURSUE"]
    assert web[1] == ["acme.com"]


def test_a_sheet_that_is_down_does_not_lose_the_verdict(database, fake_sheet, web, clever_ai):
    row = fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    fake_sheet.write_error = "Google Sheet: down"
    assert worker.work_once()["state"] == "done"
    fake_sheet.write_error = ""
    assert row["Verdict"] == ""
    run_sync("test")
    assert row["Verdict"] == "PURSUE"


def test_the_queue_drives_itself_and_stops_at_the_limit(database, fake_sheet, monkeypatch):
    monkeypatch.setenv("SYNC_TOKEN", "good")
    monkeypatch.setenv("SHEET_SCRIPT_SECRET", "secret")
    started = []
    monkeypatch.setattr(main, "start_worker", started.append)
    fake_sheet.add("Acme", "acme.com")
    client = TestClient(main.app)
    client.post("/api/sync", headers={"Authorization": "Bearer good"})
    monkeypatch.setattr(worker, "work_once", lambda: {"state": "done", "more": True})
    own = {"Authorization": f"Bearer {access.worker_token()}"}
    client.post("/api/work?left=500", headers=own)
    client.post("/api/work?left=1", headers=own)
    assert started == [8, 7]
    assert client.post("/api/work").status_code == 401


def test_new_rules_make_an_old_verdict_old(monkeypatch):
    before = worker.content_hash([])
    monkeypatch.setattr(worker, "RULES", "other rules")
    assert worker.content_hash([]) != before
