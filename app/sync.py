"""One sync: read the Sheet, queue what is new, then make the Sheet match the database."""

from app import sheet, store
from app.website import domain_of


def run_sync() -> dict:
    with store.connect() as conn:
        with conn.transaction():
            store.lock_sync(conn)
            conn.execute(store.SCHEMA)
            rows = sheet.read()
            save_rows(conn, rows)
            queued = store.update_queue(conn)
        # The new jobs are saved by now, so a failed write below cannot lose them.
        with conn.transaction():
            store.lock_sync(conn)
            written, unsynced, problem = restore_sheet(conn, rows)
    result = {"ok": not unsynced, "rows": len(rows), "queued": queued, "written": written}
    if unsynced:
        result |= {"unsynced": unsynced, "problem": problem or "some rows moved during the write"}
    return result


def save_rows(conn, rows: list[dict[str, str]]) -> None:
    known = store.read_inputs(conn)
    for row in rows:
        inputs = (row["Company"].strip(), row["Website"].strip())
        if known.get(row["Row ID"]) != inputs:
            company_id = store.save_company(conn, inputs[0], domain_of(inputs[1]))
            store.save_row(conn, row["Row ID"], company_id, *inputs)
    store.remove_other_rows(conn, [row["Row ID"] for row in rows])


def restore_sheet(conn, rows: list[dict[str, str]]) -> tuple[int, int, str]:
    """Writes only the cells that differ, which also repairs cells somebody typed over."""
    wanted = store.read_statuses(conn)
    updates = {
        row["Row ID"]: {"Status": wanted[row["Row ID"]]}
        for row in rows
        if row["Row ID"] in wanted and row["Status"] != wanted[row["Row ID"]]
    }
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
