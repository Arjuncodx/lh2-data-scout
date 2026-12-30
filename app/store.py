"""Postgres: companies, rows of the Sheet, the job queue, the evidence and the verdicts."""

import hashlib
import os
from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.evidence import Signal
from app.score import Fact

MAX_ATTEMPTS = 3
LEASE_SECONDS = 300
REFRESH_DAYS = 7
SYNC_LOCK = 20261230  # Any fixed number works; every sync uses the same one.
RUN_LOCK = 20261231
CHAT_LOCK = 20261232

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    domain text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS companies_name_without_domain
    ON companies (lower(name)) WHERE domain IS NULL;

CREATE TABLE IF NOT EXISTS sheet_rows (
    row_id uuid PRIMARY KEY,
    company_id bigint NOT NULL REFERENCES companies,
    name_input text NOT NULL,
    website_input text NOT NULL,
    synced_at timestamptz
);
CREATE INDEX IF NOT EXISTS sheet_rows_company ON sheet_rows (company_id);

CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id bigint NOT NULL REFERENCES companies,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    attempts integer NOT NULL DEFAULT 0,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_open_per_company
    ON jobs (company_id) WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_by text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    sheet_rows integer NOT NULL DEFAULT 0,
    queued integer NOT NULL DEFAULT 0,
    problem text NOT NULL DEFAULT ''
);

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS run_id bigint REFERENCES runs;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS wait_until timestamptz;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS finished_at timestamptz;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS identity text NOT NULL DEFAULT '';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS problem text NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS jobs_run ON jobs (run_id);

CREATE TABLE IF NOT EXISTS signals (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id bigint NOT NULL REFERENCES jobs,
    kind text NOT NULL,
    url text NOT NULL,
    status text NOT NULL,
    text text NOT NULL,
    detail text NOT NULL,
    source text NOT NULL,
    published_at timestamptz,
    screenshot bytea,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_id, kind, url)
);

CREATE TABLE IF NOT EXISTS verdicts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id bigint NOT NULL REFERENCES companies,
    job_id bigint NOT NULL UNIQUE REFERENCES jobs,
    verdict text NOT NULL,
    score double precision NOT NULL,
    note text NOT NULL,
    report jsonb NOT NULL,
    content_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    checked_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS verdicts_company ON verdicts (company_id, id DESC);

CREATE TABLE IF NOT EXISTS facts (
    verdict_id bigint NOT NULL REFERENCES verdicts,
    number integer NOT NULL,
    signal_id bigint NOT NULL REFERENCES signals,
    question text NOT NULL,
    direction text NOT NULL,
    strength text NOT NULL,
    asset text NOT NULL,
    quote text NOT NULL,
    claim text NOT NULL,
    day date,
    struck text NOT NULL DEFAULT '',
    PRIMARY KEY (verdict_id, number)
);

-- The kind of contract rule. Older facts have none.
ALTER TABLE facts ADD COLUMN IF NOT EXISTS rule text NOT NULL DEFAULT '';

-- Where a company and the people in its data are, for the list of laws. Each with its quote.
CREATE TABLE IF NOT EXISTS places (
    verdict_id bigint PRIMARY KEY REFERENCES verdicts ON DELETE CASCADE,
    found jsonb NOT NULL
);

-- Only the moment of each question in the chat, to limit them. The words are never saved.
CREATE TABLE IF NOT EXISTS questions (asked_at timestamptz NOT NULL DEFAULT now());
"""

READY = (
    "((status = 'queued' AND coalesce(wait_until, now()) <= now()) "
    "OR (status = 'running' AND lease_expires_at < now()))"
)


@dataclass
class Job:
    id: int
    company_id: int
    attempts: int


def connect() -> psycopg.Connection:
    # Neon's pooled address shares connections, so prepared statements are switched off.
    return psycopg.connect(
        os.environ["DATABASE_URL"], autocommit=True, connect_timeout=20, prepare_threshold=None
    )


def prepare(conn: psycopg.Connection) -> None:
    """Creates or updates the tables, once per version of SCHEMA and by one process at a time."""
    version = hashlib.sha256(SCHEMA.encode()).hexdigest()
    with conn.transaction():
        lock_sync(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS schema_versions (version text PRIMARY KEY)")
        if not conn.execute(
            "SELECT 1 FROM schema_versions WHERE version = %s", (version,)
        ).fetchone():
            conn.execute(SCHEMA)
            conn.execute("INSERT INTO schema_versions VALUES (%s)", (version,))


def lock_sync(conn: psycopg.Connection) -> None:
    """Lets one sync through at a time. Postgres releases the lock with the transaction."""
    conn.execute("SET LOCAL lock_timeout = '60s'")
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SYNC_LOCK,))


def save_company(
    conn: psycopg.Connection, name: str, domain: str | None, row_id: str | None = None
) -> int:
    """Returns the company, new or known. Another row that names it differently does not rename it."""
    conflict = "(domain)" if domain else "(lower(name)) WHERE domain IS NULL"
    return conn.execute(
        f"INSERT INTO companies (name, domain) VALUES (%s, %s) "
        f"ON CONFLICT {conflict} DO UPDATE SET name = CASE WHEN EXISTS (SELECT 1 FROM sheet_rows "
        "WHERE company_id = companies.id AND row_id IS DISTINCT FROM %s::uuid) "
        "THEN companies.name ELSE EXCLUDED.name END RETURNING id",
        (name, domain, row_id),
    ).fetchone()[0]


def read_inputs(conn: psycopg.Connection) -> dict[str, tuple[str, str]]:
    """What each known row said when we last saw it: {row ID: (company, website)}."""
    rows = conn.execute("SELECT row_id::text, name_input, website_input FROM sheet_rows")
    return {row_id: (name, website) for row_id, name, website in rows}


def save_row(
    conn: psycopg.Connection, row_id: str, company_id: int, name: str, website: str
) -> None:
    conn.execute(
        "INSERT INTO sheet_rows (row_id, company_id, name_input, website_input) "
        "VALUES (%s, %s, %s, %s) ON CONFLICT (row_id) DO UPDATE SET "
        "company_id = EXCLUDED.company_id, name_input = EXCLUDED.name_input, "
        "website_input = EXCLUDED.website_input, synced_at = NULL",
        (UUID(row_id), company_id, name, website),
    )


def remove_other_rows(conn: psycopg.Connection, keep: list[str]) -> None:
    conn.execute("DELETE FROM sheet_rows WHERE row_id <> ALL(%s::uuid[])", (keep,))


def update_queue(conn: psycopg.Connection) -> int:
    """Queues new companies and old results, and drops jobs whose rows are gone."""
    conn.execute(
        "UPDATE jobs SET status = 'cancelled' WHERE status = 'queued' AND NOT EXISTS "
        "(SELECT 1 FROM sheet_rows WHERE sheet_rows.company_id = jobs.company_id)"
    )
    return conn.execute(
        "INSERT INTO jobs (company_id) SELECT id FROM companies "
        "WHERE EXISTS (SELECT 1 FROM sheet_rows WHERE company_id = companies.id) "
        "AND NOT EXISTS (SELECT 1 FROM jobs "
        "WHERE company_id = companies.id AND status <> 'cancelled' "
        "AND created_at > now() - make_interval(days => %s)) "
        "ORDER BY id ON CONFLICT DO NOTHING",
        (REFRESH_DAYS,),
    ).rowcount


def mark_synced(conn: psycopg.Connection, synced: set[str], unsynced: set[str]) -> None:
    conn.execute(
        "UPDATE sheet_rows SET synced_at = CASE WHEN row_id = ANY(%s::uuid[]) THEN now() END "
        "WHERE row_id = ANY(%s::uuid[])",
        (list(synced), list(synced | unsynced)),
    )


def claim_job(conn: psycopg.Connection, run_id: int | None = None) -> Job | None:
    """Takes one job. Two workers can never take the same one, because of SKIP LOCKED.

    Jobs that never waited go first, so that one company cannot hold up all the others.
    """
    conn.execute(
        "UPDATE jobs SET status = 'failed', lease_expires_at = NULL, finished_at = now(), "
        "problem = 'stopped halfway three times' "
        "WHERE status = 'running' AND lease_expires_at < now() AND attempts >= %s",
        (MAX_ATTEMPTS,),
    )
    row = conn.execute(
        "UPDATE jobs SET status = 'running', attempts = attempts + 1, wait_until = NULL, "
        "run_id = coalesce(%s, (SELECT max(id) FROM runs)), "
        "lease_expires_at = now() + make_interval(secs => %s) "
        f"WHERE id = (SELECT id FROM jobs WHERE {READY} "
        "ORDER BY wait_until NULLS FIRST, id LIMIT 1 FOR UPDATE SKIP LOCKED) "
        "RETURNING id, company_id, attempts",
        (run_id, LEASE_SECONDS),
    ).fetchone()
    return Job(*row) if row else None


def has_ready_job(conn: psycopg.Connection) -> bool:
    return conn.execute(f"SELECT EXISTS (SELECT 1 FROM jobs WHERE {READY})").fetchone()[0]


def finish_job(conn: psycopg.Connection, job: Job, status: str = "done", problem: str = "") -> None:
    conn.execute(
        "UPDATE jobs SET status = %s, problem = %s, lease_expires_at = NULL, finished_at = now() "
        "WHERE id = %s",
        (status, problem, job.id),
    )


def retry_job(conn: psycopg.Connection, job: Job, problem: str) -> None:
    """The next run tries again with the saved signals. The third failure is final."""
    if job.attempts >= MAX_ATTEMPTS:
        finish_job(conn, job, "failed", problem)
    else:
        put_back(conn, job, problem, minutes=0, attempts=job.attempts)


def put_back(conn: psycopg.Connection, job: Job, problem: str, minutes: int, attempts: int) -> None:
    conn.execute(
        "UPDATE jobs SET status = 'queued', attempts = %s, problem = %s, lease_expires_at = NULL, "
        "wait_until = now() + make_interval(mins => %s) WHERE id = %s",
        (attempts, problem, minutes, job.id),
    )


def read_company(conn: psycopg.Connection, company_id: int) -> tuple[str, str | None]:
    return conn.execute(
        "SELECT name, domain FROM companies WHERE id = %s", (company_id,)
    ).fetchone()


def set_domain(conn: psycopg.Connection, company_id: int, domain: str) -> int:
    """Saves the website we found and returns the company that has it.

    That can be a company we already know. The rows then move there.
    """
    with conn.transaction():
        lock_sync(conn)
        known = conn.execute("SELECT id FROM companies WHERE domain = %s", (domain,)).fetchone()
        if known is None:
            conn.execute("UPDATE companies SET domain = %s WHERE id = %s", (domain, company_id))
            return company_id
        conn.execute(
            "UPDATE sheet_rows SET company_id = %s, synced_at = NULL WHERE company_id = %s",
            (known[0], company_id),
        )
        return known[0]


def save_signals(
    conn: psycopg.Connection, job_id: int, identity: str, signals: list[Signal]
) -> None:
    with conn.transaction():
        conn.execute("UPDATE jobs SET identity = %s WHERE id = %s", (identity, job_id))
        for signal in signals:
            conn.execute(
                "INSERT INTO signals (job_id, kind, url, status, text, detail, source, "
                "published_at, screenshot) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT DO NOTHING",
                (
                    job_id,
                    signal.kind,
                    signal.url,
                    signal.status,
                    signal.text,
                    signal.detail,
                    signal.source or signal.url,
                    signal.published_at,
                    signal.screenshot,
                ),
            )


def read_signals(conn: psycopg.Connection, job_id: int) -> tuple[str, list[Signal]]:
    identity = conn.execute("SELECT identity FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT kind, url, status, text, detail, source, published_at, NULL, id "
        "FROM signals WHERE job_id = %s ORDER BY id",
        (job_id,),
    )
    return identity, [Signal(*row) for row in rows]


def keep_old_verdict(conn: psycopg.Connection, job: Job, content_hash: str) -> bool:
    """True if nothing changed since the last verdict, which is then marked as checked today."""
    kept = conn.execute(
        "UPDATE verdicts SET checked_at = now() WHERE content_hash = %s "
        "AND id = (SELECT max(id) FROM verdicts WHERE company_id = %s) RETURNING id",
        (content_hash, job.company_id),
    ).fetchone()
    if kept:
        conn.execute("DELETE FROM signals WHERE job_id = %s", (job.id,))
    return bool(kept)


def save_verdict(
    conn: psycopg.Connection, job: Job, report: dict, facts: list[Fact], note: str, digest: str
) -> int:
    struck = report["struck"]
    with conn.transaction():
        verdict_id = conn.execute(
            "INSERT INTO verdicts (company_id, job_id, verdict, score, note, report, content_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                job.company_id,
                job.id,
                report["verdict"],
                report["score"],
                note,
                Jsonb(report),
                digest,
            ),
        ).fetchone()[0]
        for fact in facts:
            conn.execute(
                "INSERT INTO facts (verdict_id, number, signal_id, question, direction, strength, "
                "asset, quote, claim, day, struck, rule) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    verdict_id,
                    fact.number,
                    fact.signal_id,
                    fact.question,
                    fact.direction,
                    fact.strength,
                    fact.asset,
                    fact.quote,
                    fact.claim,
                    fact.day,
                    struck.get(fact.number, ""),
                    fact.rule,
                ),
            )
        finish_job(conn, job)
    return verdict_id


def read_results(conn: psycopg.Connection, company_id: int | None = None) -> list[dict]:
    """The newest state of every row in the Sheet, or only the rows of one company."""
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT sheet_rows.row_id::text, companies.id AS company_id, companies.name, companies.domain, "
            "job.status, job.problem, verdict.id AS verdict_id, verdict.verdict, verdict.score, "
            "verdict.note, verdict.report, verdict.checked_at, verdict.job_id "
            "FROM sheet_rows JOIN companies ON companies.id = sheet_rows.company_id "
            "LEFT JOIN LATERAL (SELECT * FROM jobs WHERE company_id = companies.id "
            "AND status <> 'cancelled' ORDER BY id DESC LIMIT 1) AS job ON true "
            "LEFT JOIN LATERAL (SELECT * FROM verdicts WHERE company_id = companies.id "
            "ORDER BY id DESC LIMIT 1) AS verdict ON true "
            "WHERE %(company)s::bigint IS NULL OR companies.id = %(company)s",
            {"company": company_id},
        ).fetchall()


def read_facts(conn: psycopg.Connection, verdict_ids: list[int]) -> dict[int, list[dict]]:
    facts: dict[int, list[dict]] = {verdict_id: [] for verdict_id in verdict_ids}
    with conn.cursor(row_factory=dict_row) as cursor:
        for fact in cursor.execute(
            "SELECT facts.*, signals.kind, signals.url, signals.source, signals.fetched_at "
            "FROM facts JOIN signals ON signals.id = facts.signal_id "
            "WHERE verdict_id = ANY(%s) ORDER BY verdict_id, number",
            (verdict_ids,),
        ):
            facts[fact["verdict_id"]].append(fact)
    return facts


def read_pages_of_facts(conn: psycopg.Connection, verdict_id: int) -> dict[int, str]:
    """The saved text behind every quote of one verdict: {fact number: page}."""
    return dict(
        conn.execute(
            "SELECT facts.number, signals.text FROM facts JOIN signals ON signals.id = signal_id "
            "WHERE verdict_id = %s",
            (verdict_id,),
        )
    )


def read_sources(conn: psycopg.Connection, job_id: int) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT kind, url, status, detail, fetched_at, screenshot IS NOT NULL AS has_picture "
            "FROM signals WHERE job_id = %s ORDER BY id",
            (job_id,),
        ).fetchall()


def read_texts(conn: psycopg.Connection, job_id: int) -> list[dict]:
    """Every page that could be read, for the chat."""
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT kind, url, text FROM signals WHERE job_id = %s AND status = 'ok' ORDER BY id",
            (job_id,),
        ).fetchall()


def read_places(conn: psycopg.Connection, verdict_id: int) -> dict | None:
    row = conn.execute("SELECT found FROM places WHERE verdict_id = %s", (verdict_id,)).fetchone()
    return row[0] if row else None


def save_places(conn: psycopg.Connection, verdict_id: int, found: dict) -> None:
    conn.execute(
        "INSERT INTO places VALUES (%s, %s) ON CONFLICT (verdict_id) DO NOTHING",
        (verdict_id, Jsonb(found)),
    )


def may_ask(conn: psycopg.Connection, per_minute: int, per_day: int) -> bool:
    """Counts a question for the chat, unless too many were asked. Anybody can use that page."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (CHAT_LOCK,))
        conn.execute("DELETE FROM questions WHERE asked_at < now() - interval '1 day'")
        minute, day = conn.execute(
            "SELECT count(*) FILTER (WHERE asked_at > now() - interval '1 minute'), count(*) "
            "FROM questions"
        ).fetchone()
        if minute >= per_minute or day >= per_day:
            return False
        conn.execute("INSERT INTO questions DEFAULT VALUES")
    return True


def read_picture(conn: psycopg.Connection, company_id: int) -> bytes | None:
    row = conn.execute(
        "SELECT screenshot FROM signals WHERE screenshot IS NOT NULL AND job_id = "
        "(SELECT job_id FROM verdicts WHERE company_id = %s ORDER BY id DESC LIMIT 1) LIMIT 1",
        (company_id,),
    ).fetchone()
    return row and row[0]


def reserve_run(conn: psycopg.Connection, started_by: str, pause: int) -> int | None:
    """Starts a run, but only if none began in the last seconds. Two clicks at once start one."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (RUN_LOCK,))
        # clock_timestamp, because now() is the moment before we waited for the lock.
        recent = conn.execute(
            "SELECT 1 FROM runs WHERE started_at > clock_timestamp() - make_interval(secs => %s)",
            (pause,),
        ).fetchone()
        return None if recent else start_run(conn, started_by)


def start_run(conn: psycopg.Connection, started_by: str) -> int:
    return conn.execute(
        "INSERT INTO runs (started_by) VALUES (%s) RETURNING id", (started_by,)
    ).fetchone()[0]


def finish_run(conn: psycopg.Connection, run_id: int, rows: int, queued: int, problem: str) -> None:
    conn.execute(
        "UPDATE runs SET sheet_rows = %s, queued = %s, problem = %s, finished_at = now() "
        "WHERE id = %s",
        (rows, queued, problem, run_id),
    )


def read_runs(conn: psycopg.Connection, limit: int = 50) -> list[dict]:
    """Every run with the companies it worked on. The last finished job ends the run."""
    with conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT runs.id, started_by, runs.started_at, sheet_rows, queued, runs.problem, "
            "count(jobs.id) FILTER (WHERE status = 'done') AS done, "
            "count(jobs.id) FILTER (WHERE status = 'failed') AS failed, "
            "count(jobs.id) FILTER (WHERE status = 'running') AS unfinished, "
            "count(jobs.id) FILTER (WHERE status = 'queued') AS put_back, "
            "greatest(runs.finished_at, max(jobs.finished_at)) AS finished_at "
            "FROM runs LEFT JOIN jobs ON jobs.run_id = runs.id "
            "GROUP BY runs.id ORDER BY runs.id DESC LIMIT %s",
            (limit,),
        ).fetchall()
