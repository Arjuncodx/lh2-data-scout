"""Neon access for the hosting test."""

import os
import time
from uuid import UUID

import psycopg

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS hosting_test (
    id uuid PRIMARY KEY,
    planned_seconds integer NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz
)
"""


async def connect() -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(
        os.environ["DATABASE_URL"], autocommit=True, connect_timeout=20
    )


async def record_start(run_id: UUID, planned_seconds: int) -> None:
    async with await connect() as conn:
        await conn.execute(CREATE_TABLE)
        await conn.execute(
            "INSERT INTO hosting_test (id, planned_seconds) VALUES (%s, %s)",
            (run_id, planned_seconds),
        )


async def record_finish(run_id: UUID) -> None:
    async with await connect() as conn:
        await conn.execute(
            "UPDATE hosting_test SET finished_at = clock_timestamp() WHERE id = %s", (run_id,)
        )


async def read_run(run_id: UUID) -> tuple[int, float | None] | None:
    """Returns (planned seconds, actual seconds or None if unfinished)."""
    async with await connect() as conn:
        await conn.execute(CREATE_TABLE)
        cursor = await conn.execute(
            "SELECT planned_seconds, extract(epoch FROM finished_at - started_at)::float8 "
            "FROM hosting_test WHERE id = %s",
            (run_id,),
        )
        return await cursor.fetchone()


async def time_connection() -> tuple[float, float]:
    """Returns (seconds to connect and run a query, seconds since Postgres itself started)."""
    started = time.monotonic()
    async with await connect() as conn:
        cursor = await conn.execute(
            "SELECT extract(epoch FROM clock_timestamp() - pg_postmaster_start_time())::float8"
        )
        (awake_for,) = await cursor.fetchone()
        return time.monotonic() - started, awake_for
