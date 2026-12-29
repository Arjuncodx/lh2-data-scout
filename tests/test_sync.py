import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app import report, sheet, store
from app.main import app
from app.sync import run_sync, show_history


def summary(result):
    return result["rows"], result["queued"], result["written"]


def count(conn, table, where="true"):
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]


def test_a_new_row_gets_an_id_and_a_queued_status(database, fake_sheet):
    row = fake_sheet.add("Acme", "https://www.acme.com/")
    assert summary(run_sync("test")) == (1, 1, 1)
    assert row["Row ID"] and row["Status"] == "Queued"
    assert count(database, "sheet_rows", "synced_at IS NOT NULL") == 1


def test_a_second_sync_changes_nothing(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    assert summary(run_sync("test")) == (1, 0, 0)
    assert len(fake_sheet.writes) == 1
    assert [count(database, t) for t in ("companies", "sheet_rows", "jobs")] == [1, 1, 1]


def test_two_syncs_at_once_create_no_duplicates(database, fake_sheet, monkeypatch):
    for number in range(5):
        fake_sheet.add(f"Company {number}", f"company{number}.com")
    inside, overlaps, read = threading.Lock(), [], sheet.read

    def watched_read():
        free = inside.acquire(blocking=False)
        overlaps.append(not free)
        threading.Event().wait(0.3)
        rows = read()
        if free:
            inside.release()
        return rows

    monkeypatch.setattr(sheet, "read", watched_read)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: run_sync("test"), range(2)))
    assert overlaps == [False, False]
    assert sorted(result["queued"] for result in results) == [0, 5]
    assert [count(database, t) for t in ("companies", "sheet_rows", "jobs")] == [5, 5, 5]


def test_two_rows_for_one_website_share_one_job(database, fake_sheet):
    rows = [fake_sheet.add("Acme", "acme.com"), fake_sheet.add("ACME Inc", "www.acme.com/x")]
    assert run_sync("test")["queued"] == 1
    assert [row["Status"] for row in rows] == ["Queued", "Queued"]


def test_sorting_the_sheet_changes_nothing(database, fake_sheet):
    fake_sheet.add("Zeta", "zeta.com")
    fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    fake_sheet.rows.sort(key=lambda row: row["Company"])
    assert summary(run_sync("test")) == (2, 0, 0)


def test_a_copied_row_gets_its_own_id_but_no_second_job(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    fake_sheet.rows.append(dict(fake_sheet.rows[0]))
    assert run_sync("test")["queued"] == 0
    assert fake_sheet.rows[0]["Row ID"] != fake_sheet.rows[1]["Row ID"]


def test_a_name_without_a_website_is_queued_so_we_can_look_it_up(database, fake_sheet):
    row = fake_sheet.add("Acme")
    assert run_sync("test")["queued"] == 1
    assert row["Status"] == "Queued"
    row["Website"] = "acme.com"
    assert run_sync("test")["queued"] == 1
    assert count(database, "jobs", "status = 'cancelled'") == 1


def test_an_old_result_is_checked_again_after_a_week(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    store.finish_job(database, store.claim_job(database))
    assert run_sync("test")["queued"] == 0
    database.execute("UPDATE jobs SET created_at = now() - interval '8 days'")
    assert run_sync("test")["queued"] == 1


def test_every_run_is_recorded(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    run_sync("schedule")
    store.finish_job(database, store.claim_job(database))
    (run,) = store.read_runs(database)
    assert fake_sheet.history["1"][:2] == ["1", "schedule"]
    assert (run["started_by"], run["sheet_rows"], run["queued"]) == ("schedule", 1, 1)
    assert (run["done"], run["failed"], run["unfinished"]) == (1, 0, 0)


def test_a_run_that_stopped_at_the_ai_limit_is_not_still_working(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    run_sync("schedule")
    store.put_back(database, store.claim_job(database), "AI limit", minutes=20, attempts=0)
    show_history(database)
    line = fake_sheet.history["1"]
    assert "UTC" in line[3] and line[-1] == "1 put back in the queue"


def test_a_run_that_was_killed_does_not_look_busy_for_ever(database):
    store.start_run(database, "schedule")
    (run,) = store.read_runs(database)
    assert report.history_row(run)[3] == "still working"
    database.execute("UPDATE runs SET started_at = now() - interval '1 hour'")
    (run,) = store.read_runs(database)
    assert report.history_row(run)[3] == "stopped halfway"


def test_a_company_that_waits_for_the_ai_lets_the_others_go_first(database, fake_sheet):
    for name in ("alpha", "bravo"):
        fake_sheet.add(name, f"{name}.com")
    run_sync("test")
    first = store.claim_job(database)
    store.put_back(database, first, "AI limit", minutes=0, attempts=0)
    assert store.claim_job(database).id != first.id
    assert store.claim_job(database).id == first.id


def test_a_job_belongs_to_the_run_that_started_it(database, fake_sheet):
    fake_sheet.add("Acme", "acme.com")
    ours = run_sync("schedule")["run"]
    run_sync("sheet clock")
    store.claim_job(database, ours)
    assert count(database, "jobs", f"run_id = {ours}") == 1


def test_a_very_long_name_is_cut(database, fake_sheet):
    fake_sheet.add("A" * 50_000, "acme.com")
    run_sync("test")
    assert run_sync("test")["queued"] == 0
    assert count(database, "companies", "length(name) = 300") == 1


def test_a_corrected_website_replaces_the_old_job(database, fake_sheet):
    row = fake_sheet.add("Acme", "acmee.com")
    run_sync("test")
    row["Website"] = "acme.com"
    assert run_sync("test")["queued"] == 1
    assert count(database, "jobs", "status = 'cancelled'") == 1
    assert count(database, "jobs", "status = 'queued'") == 1


def test_a_deleted_row_is_dropped_and_can_come_back(database, fake_sheet):
    row = fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    fake_sheet.rows.clear()
    run_sync("test")
    assert count(database, "jobs", "status = 'queued'") == 0
    fake_sheet.rows.append(row)
    assert run_sync("test")["queued"] == 1


def test_typed_over_results_are_restored(database, fake_sheet):
    row = fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    row["Status"] = "my own text"
    assert run_sync("test")["written"] == 1
    assert row["Status"] == "Queued"


def test_a_failed_write_keeps_the_job_and_the_next_sync_retries(database, fake_sheet):
    row = fake_sheet.add("Acme", "acme.com")
    fake_sheet.write_error = "Google Sheet: down"
    result = run_sync("test")
    assert (result["ok"], result["unsynced"], result["problem"]) == (False, 1, "Google Sheet: down")
    assert count(database, "jobs", "status = 'queued'") == 1
    assert count(database, "sheet_rows", "synced_at IS NULL") == 1
    fake_sheet.write_error = ""
    assert summary(run_sync("test")) == (1, 0, 1)
    assert row["Status"] == "Queued"


def test_a_failed_read_changes_nothing(database, fake_sheet, monkeypatch):
    fake_sheet.add("Acme", "acme.com")
    run_sync("test")

    def broken():
        raise sheet.SheetError("Google Sheet: down")

    monkeypatch.setattr(sheet, "read", broken)
    monkeypatch.setenv("SYNC_TOKEN", "good")
    monkeypatch.setenv("SHEET_SCRIPT_SECRET", "secret")
    answer = TestClient(app).post("/api/sync", headers={"Authorization": "Bearer good"})
    assert answer.status_code == 502
    assert [count(database, t) for t in ("companies", "sheet_rows", "jobs")] == [1, 1, 1]


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer wrong"}])
def test_sync_needs_its_token(monkeypatch, header):
    monkeypatch.setenv("SYNC_TOKEN", "good")
    monkeypatch.setenv("SHEET_SCRIPT_SECRET", "secret")
    assert TestClient(app).post("/api/sync", headers=header).status_code == 401


def add_jobs(conn, how_many):
    for number in range(how_many):
        company = store.save_company(conn, f"Company {number}", f"company{number}.com")
        conn.execute("INSERT INTO jobs (company_id) VALUES (%s)", (company,))


def test_workers_never_take_the_same_job(database):
    add_jobs(database, 5)

    def worker(_):
        with store.connect() as conn:
            return store.claim_job(conn)

    with ThreadPoolExecutor(8) as pool:
        jobs = [job.id for job in pool.map(worker, range(8)) if job]
    assert len(jobs) == len(set(jobs)) == 5


def test_a_stopped_job_is_retried_three_times_then_fails(database):
    add_jobs(database, 1)
    for attempt in (1, 2, 3):
        assert store.claim_job(database).attempts == attempt
        assert store.claim_job(database) is None  # Somebody is still working on it.
        database.execute("UPDATE jobs SET lease_expires_at = now() - interval '1 second'")
    assert store.claim_job(database) is None
    assert count(database, "jobs", "status = 'failed'") == 1


def test_a_second_name_for_a_known_website_does_not_rename_it(database, fake_sheet):
    row = fake_sheet.add("Acme", "acme.com")
    run_sync("test")
    fake_sheet.add("Acme Pricing Page", "https://acme.com/pricing")
    run_sync("test")
    assert database.execute("SELECT name FROM companies").fetchall() == [("Acme",)]
    fake_sheet.rows.pop()
    row["Company"] = "Acme Health"  # Its own row may rename it.
    run_sync("test")
    run_sync("test")
    assert database.execute("SELECT name FROM companies").fetchall() == [("Acme Health",)]
