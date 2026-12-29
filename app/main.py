"""The web app."""

import logging
from typing import Annotated

import httpx
import psycopg
from fastapi import Body, Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from app import access, report, sheet, sync, worker

JOBS_PER_RUN = 8  # Protects the free hosting and AI limits.
log = logging.getLogger(__name__)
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
    return {"app": "LH2 Data Scout", "stage": 6, "running": True}


@app.post("/api/sync")
def sync_now(who: Annotated[str, Depends(access.caller)], work: bool = True) -> dict:
    """Reads the Sheet. The GitHub schedule sends work=false, because it drives the worker."""
    return sync_and_work(who) if work else sync.run_sync(who)


@app.post("/api/sheet-edit")
def sheet_was_edited(body: Annotated[dict, Body()]) -> dict:
    """The script behind the Google Sheet calls this when somebody edits a company."""
    access.read_signed(body)
    return sync_and_work("sheet edit")


@app.post("/api/work", dependencies=[Depends(access.caller)])
def work(left: int = 1) -> dict:
    """Handles one company, then starts a new request for the next one."""
    result = worker.work_once()
    if result["more"] and left > 1:
        start_worker(min(left, JOBS_PER_RUN) - 1)
    return result


def sync_and_work(started_by: str) -> dict:
    result = sync.run_sync(started_by)
    if result["more"]:
        start_worker(JOBS_PER_RUN)
    return result


def start_worker(left: int) -> None:
    """Sends the request and does not wait for the answer, which comes minutes later."""
    try:
        response = httpx.post(
            f"{report.app_url()}/api/work",
            params={"left": left},
            headers={"Authorization": f"Bearer {access.worker_token()}"},
            timeout=httpx.Timeout(20, read=3),
        )
        response.raise_for_status()
    except httpx.ReadTimeout:
        pass  # Normal: the worker is busy now.
    except httpx.HTTPError as error:
        # The jobs are safe in the database, and the next scheduled run picks them up.
        log.warning("the next worker did not start: %s", type(error).__name__)
