"""One sync: read the Sheet, queue what is new, then make the Sheet match the database."""

import logging

from app import report, sheet, store
from app.website import domain_of

RUNS_TO_REFRESH = 10
MAX_INPUT = 300  # A name goes into every AI prompt, so nobody may paste a whole page there.
log = logging.getLogger(__name__)


def run_sync(started_by: str, run_id: int | None = None) -> dict:
    """The run can already be in the database, if somebody had to reserve it first."""
    with store.connect() as conn:
        store.prepare(conn)
        run_id = run_id or store.start_run(conn, started_by)
        rows: list[dict[str, str]] = []
        queued = written = unsynced = 0
        problem = "stopped halfway"
        try:
            with conn.transaction():
                store.lock_sync(conn)
                rows = sheet.read()
                save_rows(conn, rows)
                queued = store.update_queue(conn)
            # The new jobs are saved by now, so a failed write below cannot lose them.
            with conn.transaction():
                store.lock_sync(conn)
                written, unsynced, problem = restore_sheet(conn, rows)
        except sheet.SheetError as error:
            problem = str(error)
            raise
        finally:
            store.finish_run(conn, run_id, len(rows), queued, problem)
        show_history(conn)
        more = store.has_ready_job(conn)
    result = {
        "ok": not unsynced,
        "run": run_id,
        "rows": len(rows),
        "queued": queued,
        "written": written,
        "more": more,
    }
    if unsynced:
        result |= {"unsynced": unsynced, "problem": problem or "some rows moved during the write"}
    return result


def save_rows(conn, rows: list[dict[str, str]]) -> None:
    store.remove_other_rows(conn, [row["Row ID"] for row in rows])
    known = store.read_inputs(conn)
    for row in rows:
        inputs = (row["Company"].strip()[:MAX_INPUT], row["Website"].strip()[:MAX_INPUT])
        if known.get(row["Row ID"]) != inputs:
            company_id = store.save_company(conn, inputs[0], domain_of(inputs[1]), row["Row ID"])
            store.save_row(conn, row["Row ID"], company_id, *inputs)


def restore_sheet(conn, rows: list[dict[str, str]]) -> tuple[int, int, str]:
    """Writes only the cells that differ, which also repairs cells somebody typed over."""
    results = store.read_results(conn)
    facts = store.read_facts(conn, [r["verdict_id"] for r in results if r["verdict_id"]])
    wanted = {r["row_id"]: report.make_cells(r, facts.get(r["verdict_id"], [])) for r in results}
    updates = {}
    for row in rows:
        cells = wanted.get(row["Row ID"], {})
        # A Sheet with the older script has no column "LH2 priority", so it does not name it.
        different = {name: text for name, text in cells.items() if row.get(name, text) != text}
        if different:
            updates[row["Row ID"]] = different
    written: set[str] = set()
    problem = ""
    if updates:
        try:
            written = sheet.write(updates)
        except sheet.SheetError as error:
            problem = str(error)
    unsynced = set(updates) - written
    store.mark_synced(conn, set(wanted) - unsynced, unsynced)
    return len(written), len(unsynced), problem


def show_history(conn) -> None:
    """Best effort: a missed line is written by the next run."""
    rows = [report.history_row(run) for run in store.read_runs(conn, RUNS_TO_REFRESH)]
    try:
        sheet.write_history(rows[::-1])
    except sheet.SheetError as error:
        log.warning("Run_History was not updated: %s", error)
