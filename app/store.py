"""Postgres: the companies, the rows of the Sheet and the job queue."""

import os
from dataclasses import dataclass
from uuid import UUID

import psycopg

MAX_ATTEMPTS = 3
LEASE_SECONDS = 300
SYNC_LOCK = 20261230  # Any fixed number works; every sync uses the same one.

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
"""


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


def lock_sync(conn: psycopg.Connection) -> None:
    """Lets one sync through at a time. Postgres releases the lock with the transaction."""
    conn.execute("SET LOCAL lock_timeout = '60s'")
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SYNC_LOCK,))


def save_company(conn: psycopg.Connection, name: str, domain: str | None) -> int:
    conflict = "(domain)" if domain else "(lower(name)) WHERE domain IS NULL"
    return conn.execute(
        f"INSERT INTO companies (name, domain) VALUES (%s, %s) "
        f"ON CONFLICT {conflict} DO UPDATE SET name = EXCLUDED.name RETURNING id",
        (name, domain),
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
    """Queues companies that never had a job, and drops jobs whose rows are gone."""
    conn.execute(
        "UPDATE jobs SET status = 'cancelled' WHERE status = 'queued' AND NOT EXISTS "
        "(SELECT 1 FROM sheet_rows WHERE sheet_rows.company_id = jobs.company_id)"
    )
    return conn.execute(
        "INSERT INTO jobs (company_id) SELECT id FROM companies "
        "WHERE domain IS NOT NULL "
        "AND EXISTS (SELECT 1 FROM sheet_rows WHERE company_id = companies.id) "
        "AND NOT EXISTS (SELECT 1 FROM jobs "
        "WHERE company_id = companies.id AND status <> 'cancelled') "
        "ORDER BY id"
    ).rowcount


def read_statuses(conn: psycopg.Connection) -> dict[str, str]:
    """The text each row should show in its Status column."""
    rows = conn.execute(
        "SELECT sheet_rows.row_id::text, CASE WHEN companies.domain IS NULL "
        "THEN 'NEEDS WEBSITE' ELSE initcap(latest.status) END "
        "FROM sheet_rows JOIN companies ON companies.id = sheet_rows.company_id "
        "LEFT JOIN LATERAL (SELECT status FROM jobs WHERE company_id = companies.id "
        "AND status <> 'cancelled' ORDER BY id DESC LIMIT 1) AS latest ON true"
    )
    return dict(rows.fetchall())


def mark_synced(conn: psycopg.Connection, synced: set[str], unsynced: set[str]) -> None:
    conn.execute(
        "UPDATE sheet_rows SET synced_at = CASE WHEN row_id = ANY(%s::uuid[]) THEN now() END "
        "WHERE row_id = ANY(%s::uuid[])",
        (list(synced), list(synced | unsynced)),
    )


def claim_job(conn: psycopg.Connection) -> Job | None:
    """Takes one job. Two workers can never take the same one, because of SKIP LOCKED."""
    conn.execute(
        "UPDATE jobs SET status = 'failed', lease_expires_at = NULL "
        "WHERE status = 'running' AND lease_expires_at < now() AND attempts >= %s",
        (MAX_ATTEMPTS,),
    )
    row = conn.execute(
        "UPDATE jobs SET status = 'running', attempts = attempts + 1, "
        "lease_expires_at = now() + make_interval(secs => %s) "
        "WHERE id = (SELECT id FROM jobs WHERE status = 'queued' "
        "OR (status = 'running' AND lease_expires_at < now()) "
        "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) "
        "RETURNING id, company_id, attempts",
        (LEASE_SECONDS,),
    ).fetchone()
    return Job(*row) if row else None
