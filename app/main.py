"""The web app."""

import contextlib
import hashlib
import hmac
import os
import secrets
from typing import Annotated

import httpx
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app import report, sheet, sync, worker

JOBS_PER_RUN = 8  # Protects the free hosting and AI limits.


def check_token(setting: str, authorization: str) -> None:
    expected = os.environ.get(setting, "")
    if not expected:
        raise HTTPException(503, f"{setting} is not set on the server")
    if not secrets.compare_digest(authorization.encode(), f"Bearer {expected}".encode()):
        raise HTTPException(401, "Wrong or missing token")


def require_sync_token(authorization: Annotated[str, Header()] = "") -> None:
    check_token("SYNC_TOKEN", authorization)


def require_worker(authorization: Annotated[str, Header()] = "") -> None:
    """The app calls itself with a token made from a secret that both sides already have."""
    given = authorization.removeprefix("Bearer ").encode()
    if not secrets.compare_digest(given, worker_token().encode()):
        check_token("SYNC_TOKEN", authorization)


app = FastAPI(title="LH2 Data Scout", docs_url=None, redoc_url=None, openapi_url=None)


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
    return {"app": "LH2 Data Scout", "stage": 3, "running": True}


@app.post("/api/sync", dependencies=[Depends(require_sync_token)])
def sync_sheet(started_by: str = "manual") -> dict:
    result = sync.run_sync(started_by[:40])
    if result["more"]:
        start_worker(JOBS_PER_RUN)
    return result


@app.post("/api/work", dependencies=[Depends(require_worker)])
def work(left: int = 1) -> dict:
    """Handles one company, then starts a new request for the next one."""
    result = worker.work_once()
    if result["more"] and left > 1:
        start_worker(min(left, JOBS_PER_RUN) - 1)
    return result


def worker_token() -> str:
    secret = os.environ["SHEET_SCRIPT_SECRET"].encode()
    return hmac.new(secret, b"worker", hashlib.sha256).hexdigest()


def start_worker(left: int) -> None:
    """Sends the request and does not wait for the answer, which comes minutes later."""
    with contextlib.suppress(httpx.ReadTimeout):
        httpx.post(
            f"{report.app_url()}/api/work",
            params={"left": left},
            headers={"Authorization": f"Bearer {worker_token()}"},
            timeout=httpx.Timeout(20, read=3),
        )
