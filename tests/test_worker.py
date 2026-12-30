from fastapi.testclient import TestClient

from app import access, llm, lookup, main, worker
from app.evidence import Signal
from app.sync import run_sync
from tests.conftest import HOLDS, OWNS


def work(*companies, sheet):
    rows = [sheet.add(*company) for company in companies]
    run_sync("test")
    results = [worker.work_once() for _ in companies]
    return rows, results


def test_a_row_becomes_a_verdict_with_proof(database, fake_sheet, web, clever_ai):
    (row,), (result,) = work(("Acme", "acme.com"), sheet=fake_sheet)
    assert result == {"state": "done", "company": "Acme", "more": False}
    assert (row["Status"], row["Verdict"], row["Confidence"]) == (
        "Done",
        "PURSUE",
        "46% (public proof)",
    )
    assert HOLDS in row["Evidence"] and "https://acme.com/terms" in row["Evidence"]
    assert row["Follow-up question"] == "Which recordings?"
    assert row["Environment fit"] == "No: No software."
    assert row["LH2 priority"] == "HIGH: medical data, similar to LH2's skin disease dataset"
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
    clever_ai.answers["Found"] = {"company": None, "people": [], "kinds": []}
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
    monkeypatch.setattr(main, "start_worker", lambda left, run: started.append((left, run)))
    fake_sheet.add("Acme", "acme.com")
    client = TestClient(main.app)
    client.post("/api/sync", headers={"Authorization": "Bearer good"})
    monkeypatch.setattr(worker, "work_once", lambda run: {"state": "done", "more": True})
    own = {"Authorization": f"Bearer {access.worker_token()}"}
    client.post("/api/work?left=500&run=1", headers=own)
    client.post("/api/work?left=1&run=1", headers=own)
    assert started == [(8, 1), (7, 1)]
    assert client.post("/api/work").status_code == 401


def test_new_rules_make_an_old_verdict_old(monkeypatch):
    before = worker.content_hash([])
    monkeypatch.setattr(worker, "RULES", "other rules")
    assert worker.content_hash([]) != before


def test_a_long_ai_limit_waits_longer_and_stops_the_run(database, fake_sheet, web, clever_ai):
    clever_ai.answers["Judgment"] = llm.LLMUnavailable("limit", seconds=43_000)
    fake_sheet.add("Acme", "acme.com")
    fake_sheet.add("Bravo", "bravo.com")
    run_sync("test")
    assert worker.work_once()["more"] is False  # Bravo would only fail too.
    minutes = "SELECT round(extract(epoch FROM wait_until - now()) / 60) FROM jobs ORDER BY id"
    assert database.execute(minutes).fetchone()[0] == 120


def test_a_pass_says_when_a_data_deal_could_have_been_missed():
    site = Signal("website", "https://acme.com/", "ok", "text")
    silent = Signal("news", "", "failed", detail="GDELT did not answer")
    assert "could not be checked" in worker.honest_note([site, silent], "PASS")
    assert worker.honest_note([site, silent], "EXPLORE") == ""
    assert worker.honest_note([site], "PASS") == ""


def test_a_company_that_already_licenses_its_data_gets_a_badge(
    database, fake_sheet, web, clever_ai
):
    clever_ai.answers["FoundFacts"]["facts"][1]["rights_rule"] = "licenses_data_now"
    (row,), _ = work(("Acme", "acme.com"), sheet=fake_sheet)
    client = TestClient(main.app)
    (company,) = client.get("/api/companies").json()
    badge = company["badge"]
    assert (badge["name"], badge["quote"]) == ("Already licenses data", OWNS)
    assert badge["link"].startswith("https://acme.com/terms")
    assert row["Verdict"] == "PURSUE"  # The same as without the badge.
    saved = client.get("/api/companies/1").json()["report"]["lh2"]["criteria"]["unsold"]
    assert saved == {"answer": "no", "facts": [1]}  # Contracts are read first.
    # Results from before the badge existed stay readable.
    database.execute("UPDATE verdicts SET report = report - 'badge'")
    assert client.get("/api/companies").json()[0]["badge"] is None
