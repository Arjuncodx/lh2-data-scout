"""The web app: sync, plus the Stage 0 hosting test."""

import asyncio
import os
import secrets
import time
from typing import Annotated, Literal
from uuid import UUID

import psutil
import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app import db, sheet, sync
from app.browser import screenshot_site

# A paused server finishes late, so finishing well after the plan counts as a failure.
ALLOWED_DELAY_SECONDS = 5
# Postgres that started this recently was woken by our own connection.
JUST_WOKEN_SECONDS = 15

test_calls = 0


def check_token(setting: str, authorization: str) -> None:
    expected = os.environ.get(setting, "")
    if not expected:
        raise HTTPException(503, f"{setting} is not set on the server")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(401, "Wrong or missing token")


def require_token(authorization: Annotated[str, Header()] = "") -> None:
    global test_calls
    check_token("HOSTING_TEST_TOKEN", authorization)
    test_calls += 1


def require_sync_token(authorization: Annotated[str, Header()] = "") -> None:
    check_token("SYNC_TOKEN", authorization)


app = FastAPI(title="LH2 Data Scout", docs_url=None, redoc_url=None, openapi_url=None)
tests = APIRouter(prefix="/test", dependencies=[Depends(require_token)])


@app.exception_handler(psycopg.Error)
@app.exception_handler(KeyError)
async def database_problem(_: Request, error: Exception) -> JSONResponse:
    # Only the error type: the message can contain the database host and user.
    return JSONResponse({"ok": False, "error": type(error).__name__}, status_code=503)


@app.exception_handler(sheet.SheetError)
async def sheet_problem(_: Request, error: sheet.SheetError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(error)}, status_code=502)


@app.get("/")
def home() -> dict:
    return {"app": "LH2 Data Scout", "stage": 1, "running": True}


@app.post("/api/sync", dependencies=[Depends(require_sync_token)])
def sync_sheet() -> dict:
    return sync.run_sync()


@tests.get("/browser")
async def browser_check(site: Literal["simple", "heavy"] = "simple") -> dict:
    return await screenshot_site(site)


@tests.get("/long")
async def long_check(seconds: Annotated[int, Query(ge=1, le=280)] = 120) -> dict:
    started = time.monotonic()
    await asyncio.sleep(seconds)
    return {
        "ok": True,
        "asked_seconds": seconds,
        "ran_seconds": round(time.monotonic() - started, 1),
    }


@tests.post("/disconnect/{run_id}")
async def disconnect_start(run_id: UUID, seconds: Annotated[int, Query(ge=1, le=120)] = 20) -> dict:
    await db.record_start(run_id, seconds)
    await asyncio.sleep(seconds)
    await db.record_finish(run_id)
    return {"ok": True}


def judge_disconnect(run: tuple[int, float | None] | None) -> dict:
    if run is None:
        return {"ok": False, "result": "never started"}
    planned, actual = run
    if actual is None:
        return {"ok": False, "result": "stopped before finishing", "planned_seconds": planned}
    on_time = actual <= planned + ALLOWED_DELAY_SECONDS
    return {
        "ok": on_time,
        "result": "kept running" if on_time else "was paused, then finished late",
        "planned_seconds": planned,
        "actual_seconds": round(actual, 1),
    }


@tests.get("/disconnect/{run_id}")
async def disconnect_result(run_id: UUID) -> dict:
    return judge_disconnect(await db.read_run(run_id))


@tests.get("/cold")
async def cold_check() -> dict:
    first_call = test_calls == 1
    server_age = time.time() - psutil.Process().create_time()
    connect_seconds, database_awake_for = await db.time_connection()
    database_was_asleep = database_awake_for < JUST_WOKEN_SECONDS
    return {
        "ok": first_call and database_was_asleep,
        "app_was_cold": first_call,
        "server_age_seconds": round(server_age, 2),
        "database_was_asleep": database_was_asleep,
        "database_awake_for_seconds": round(database_awake_for, 1),
        "database_connect_seconds": round(connect_seconds, 2),
    }


app.include_router(tests)
