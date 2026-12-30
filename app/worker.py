"""Works on one company at a time: collect, extract, judge, save, then write the Sheet."""

import asyncio
import hashlib
import logging
import threading
import time
from datetime import UTC, datetime

import psycopg

from app import (
    badges,
    collect,
    extract,
    judge,
    lh2,
    llm,
    lookup,
    report,
    rules,
    score,
    sheet,
    store,
    sync,
)
from app.evidence import Signal

BUDGET_SECONDS = 240  # Vercel stops a request after 300 seconds; the rest is for the Sheet.
RULES = (
    f"{extract.SYSTEM}{extract.RIGHTS_RULES}{judge.SYSTEM}{lh2.PROMPT}{judge.CHALLENGE}"
    f"{score.WEIGHTS}{score.SOURCE}"
)
PLACES_SECONDS = 40
AI_WAIT_MINUTES = (20, 120)  # Free limits often come back earlier than the service says.
log = logging.getLogger(__name__)
one_at_a_time = threading.Lock()  # Two browsers do not fit in the memory of one container.


def work_once(run_id: int | None = None) -> dict:
    """Handles one job. Says "busy" if this container is already working, "idle" if none is left."""
    if not one_at_a_time.acquire(blocking=False):
        return {"state": "busy", "more": False}
    try:
        started = time.monotonic()
        with store.connect() as conn:
            job = store.claim_job(conn, run_id)
            if job is None:
                return {"state": "idle", "more": False}
            name, _ = store.read_company(conn, job.company_id)
            show_in_sheet(conn, job.company_id)
        # The research takes minutes, so the database connection is not kept open for it.
        state = research(job, BUDGET_SECONDS - (time.monotonic() - started))
        if state == "done" and time.monotonic() - started < BUDGET_SECONDS - PLACES_SECONDS:
            find_places(job.company_id)
        with store.connect() as conn:
            show_in_sheet(conn, job.company_id)
            sync.show_history(conn)
            # Without an AI the next company would only fail too, so this run stops here.
            more = state != "waiting" and store.has_ready_job(conn)
            return {"state": state, "company": name, "more": more}
    finally:
        one_at_a_time.release()


def find_places(company_id: int) -> dict | None:
    """The facts behind the list of laws. An extra: the verdict is already saved without them."""
    with store.connect() as conn:
        result = store.read_results(conn, company_id)[0]
        if not result["verdict_id"]:
            return None
        if found := store.read_places(conn, result["verdict_id"]):
            return found
        facts = store.read_facts(conn, [result["verdict_id"]])[result["verdict_id"]]
        pages = store.read_texts(conn, result["job_id"])
    try:
        found = asyncio.run(
            asyncio.wait_for(rules.find_places(result["name"], facts, pages), PLACES_SECONDS)
        )
    except (llm.LLMUnavailable, TimeoutError):
        return None  # The company page asks again when somebody opens it.
    with store.connect() as conn:
        store.save_places(conn, result["verdict_id"], found)
    return found


def research(job: store.Job, seconds: float) -> str:
    try:
        asyncio.run(asyncio.wait_for(process(job), seconds))
        return "done"
    except llm.LLMUnavailable as error:
        log.warning("job %s: no AI available: %s", job.id, error)
        with store.connect() as conn:
            # Not the company's fault, so this does not count as an attempt.
            problem = f"AI limit reached ({error})"[:500]
            shortest, longest = AI_WAIT_MINUTES
            minutes = min(max(error.seconds / 60, shortest), longest)
            store.put_back(conn, job, problem, round(minutes), job.attempts - 1)
        return "waiting"
    except Exception as error:
        # One broken company must never stop the others.
        log.exception("job %s failed", job.id)
        problem = "took too long" if isinstance(error, TimeoutError) else type(error).__name__
        with store.connect() as conn:
            store.retry_job(conn, job, problem)
        return "failed"


async def process(job: store.Job) -> None:
    with store.connect() as conn:
        name, domain = store.read_company(conn, job.company_id)
        identity, signals = store.read_signals(conn, job.id)
    if domain is None:
        domain = await lookup.find_website(name)
        with store.connect() as conn:
            if domain is None:
                store.finish_job(conn, job, problem="no website we could confirm")
                return
            owner = store.set_domain(conn, job.company_id, domain)
            if owner != job.company_id:
                store.finish_job(conn, job, "cancelled", "same website as another company")
                store.update_queue(conn)
                job.company_id = owner  # Its rows are the ones to update in the Sheet now.
                return
    if not signals:  # A second attempt uses the pages that the first one saved.
        found = await collect.collect(name, domain)
        with store.connect() as conn:
            store.save_signals(conn, job.id, found.identity, found.signals)
            identity, signals = store.read_signals(conn, job.id)
    digest = content_hash(signals)
    with store.connect() as conn:
        if store.keep_old_verdict(conn, job, digest):
            store.finish_job(conn, job, problem="nothing changed, so the old verdict stays")
            return
    checked = await extract.extract_facts(name, domain, identity, signals)
    result = await judge.judge(name, identity, checked.facts, datetime.now(UTC).date())
    result.models["reader"] = checked.reader
    badge = badges.find(checked.facts, result.asset, result.struck)
    if badge and badge["name"] == badges.LICENSES and result.lh2:
        lh2.already_sold(result.lh2, badge["fact"])
    details = result.to_json() | {
        "badge": badge,
        "identity": identity,
        "extracted": len(checked.facts) + len(checked.dropped),
        "dropped": [
            {"question": fact.question, "quote": fact.quote[:300], "reason": reason}
            for fact, reason in checked.dropped
        ],
    }
    with store.connect() as conn:
        store.save_verdict(
            conn, job, details, checked.facts, honest_note(signals, result.verdict), digest
        )


def honest_note(signals: list[Signal], verdict: str) -> str:
    """An honest status when an important source could not be read."""
    pages = [signal for signal in signals if signal.kind == "website"]
    if any(page.status == "ok" for page in pages):
        silent = {s.kind for s in signals if s.status == "failed" and s.kind in ("news", "filing")}
        if verdict == score.PASS and silent:
            # Nobody opens a PASS again, so it must say that a data deal could have been missed.
            return "Done, but news or company filings could not be checked"
        return ""
    if any(page.status == "blocked" for page in pages):
        return "Done, but the website refuses bots"
    return "Done, but the website did not open"


def content_hash(signals: list[Signal]) -> str:
    """Changes when a page changes, and also when our own rules or prompts change."""
    texts = [RULES, *sorted(f"{s.kind} {s.url} {s.status} {s.text}" for s in signals)]
    return hashlib.sha256("\n".join(texts).encode()).hexdigest()


def show_in_sheet(conn: psycopg.Connection, company_id: int) -> None:
    """Best effort: a row that could not be written is repaired by the next sync."""
    try:
        # Under the same lock as a sync, so an older text can never replace a newer one.
        with conn.transaction():
            store.lock_sync(conn)
            write_rows(conn, company_id)
    except psycopg.errors.LockNotAvailable:
        log.warning("the Sheet was not updated: another sync is still busy")


def write_rows(conn: psycopg.Connection, company_id: int) -> None:
    results = store.read_results(conn, company_id)
    facts = store.read_facts(conn, [r["verdict_id"] for r in results if r["verdict_id"]])
    cells = {r["row_id"]: report.make_cells(r, facts.get(r["verdict_id"], [])) for r in results}
    if not cells:
        return
    try:
        written = sheet.write(cells)
    except sheet.SheetError as error:
        log.warning("the Sheet was not updated: %s", error)
        written = set()
    store.mark_synced(conn, written, set(cells) - written)
