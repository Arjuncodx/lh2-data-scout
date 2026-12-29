"""The web app: pages for people, addresses for programs, and the doors that start work."""

import logging
import os
from pathlib import Path
from typing import Annotated

import httpx
import psycopg
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import access, report, sheet, store, sync, views, worker

JOBS_PER_RUN = 8  # Protects the free hosting and AI limits.
SECONDS_BETWEEN_CLICKS = 120  # Anybody can press the button, so it works only this often.
MESSAGES = {
    "started": "The agent read the Sheet and is working on what is new. This page updates itself.",
    "nothing": "The agent read the Sheet. Everything in it is already checked.",
    "sheet": "The Google Sheet did not answer. The next scheduled run tries again.",
    "wait": "A run started less than two minutes ago. Please wait a moment.",
}
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; img-src 'self'; form-action 'self'; "
        "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
        "font-src https://fonts.gstatic.com; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
HERE = Path(__file__).parent
log = logging.getLogger(__name__)
app = FastAPI(title="LH2 Data Scout", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"))
templates = Jinja2Templates(directory=HERE / "templates")


@app.middleware("http")
async def add_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers.update(HEADERS)
    return response


@app.exception_handler(psycopg.Error)
@app.exception_handler(KeyError)
async def database_problem(_: Request, error: Exception) -> JSONResponse:
    # Only the error type: the message can contain the database host and user.
    log.error("request failed: %s", type(error).__name__)
    return JSONResponse({"ok": False, "error": type(error).__name__}, status_code=503)


@app.exception_handler(sheet.SheetError)
async def sheet_problem(_: Request, error: sheet.SheetError) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(error)}, status_code=502)


@app.get("/", response_class=HTMLResponse)
def show_companies(
    request: Request, verdict: str = "", q: str = "", message: str = ""
) -> HTMLResponse:
    with store.connect() as conn:
        everything = find_companies(conn)
        runs = store.read_runs(conn, 1)
    found = [company for company in everything if matches(company, verdict, 0, q)]
    order = list(views.VERDICTS)
    found.sort(
        key=lambda company: (
            order.index(company["verdict"]) if company["verdict"] else len(order),
            -(company["evidence_score"] or 0),
        )
    )
    return templates.TemplateResponse(
        request,
        "companies.html",
        {
            "companies": found,
            "total": len(everything),
            "counts": {key: sum(c["verdict"] == key for c in everything) for key in order},
            "verdicts": views.VERDICTS,
            "verdict": verdict,
            "q": q,
            "message": MESSAGES.get(message),
            "last_run": views.clock(runs[0]["started_at"]) if runs else "",
            "working": any(c["status"] in ("Queued", "Researching") for c in everything),
        },
    )


@app.get("/company/{company_id}", response_class=HTMLResponse)
def show_company(request: Request, company_id: int) -> HTMLResponse:
    with store.connect() as conn:
        result, facts, sources = find_company(conn, company_id)
        pages = store.read_pages_of_facts(conn, result["verdict_id"] or 0)
    for fact in facts:
        fact["text"] = pages[fact["number"]]
    return templates.TemplateResponse(
        request,
        "company.html",
        {
            "company": views.company_line(result),
            "d": views.dossier(result, facts, sources) if result["verdict_id"] else None,
            "working": result["status"] in ("queued", "running"),
        },
    )


@app.get("/company/{company_id}/home.jpg")
def show_picture(company_id: int) -> Response:
    with store.connect() as conn:
        picture = store.read_picture(conn, company_id)
    if picture is None:
        raise HTTPException(404, "No picture of this company")
    return Response(picture, media_type="image/jpeg")


@app.post("/run")
def run_now(request: Request) -> RedirectResponse:
    """The button on the web page. It needs no password, so it works only every two minutes."""
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Use the button on our own page")
    with store.connect() as conn:
        store.prepare(conn)
        run_id = store.reserve_run(conn, "web page", SECONDS_BETWEEN_CLICKS)
    if run_id is None:
        message = "wait"
    else:
        try:
            message = "started" if sync_and_work("web page", run_id)["more"] else "nothing"
        except sheet.SheetError as error:
            log.warning("run %s: %s", run_id, error)
            message = "sheet"
    return RedirectResponse(f"/?message={message}", status_code=303)


@app.get("/api/health")
def health() -> dict:
    """Says which version is running, without touching the database."""
    return {"ok": True, "version": os.environ.get("VERCEL_GIT_COMMIT_SHA", "local")[:7]}


@app.get("/api/companies")
def list_companies(verdict: str = "", min_confidence: float = 0, q: str = "") -> list[dict]:
    with store.connect() as conn:
        return [c for c in find_companies(conn) if matches(c, verdict, min_confidence, q)]


@app.get("/api/companies/{company_id}")
def read_company(company_id: int) -> dict:
    with store.connect() as conn:
        return views.company_details(*find_company(conn, company_id))


@app.get("/api/runs")
def list_runs() -> list[dict]:
    with store.connect() as conn:
        return store.read_runs(conn)


def find_companies(conn: psycopg.Connection) -> list[dict]:
    # Two rows of the Sheet can name the same company, which is shown once.
    by_id = {result["company_id"]: result for result in store.read_results(conn)}
    return [views.company_line(result) for result in by_id.values()]


def find_company(conn: psycopg.Connection, company_id: int) -> tuple[dict, list[dict], list[dict]]:
    results = store.read_results(conn, company_id)
    if not results:
        raise HTTPException(404, "This company is not in the Sheet")
    result = results[0]
    if not result["verdict_id"]:
        return result, [], []
    facts = store.read_facts(conn, [result["verdict_id"]])[result["verdict_id"]]
    return result, facts, store.read_sources(conn, result["job_id"])


def matches(company: dict, verdict: str, min_confidence: float, q: str) -> bool:
    text = f"{company['name']} {company['domain']} {company['what_they_have']}".lower()
    return (
        (not verdict or company["verdict"] == verdict.upper())
        and (company["evidence_score"] or 0) >= min_confidence
        and q.strip().lower() in text
    )


@app.post("/api/sync")
def sync_now(who: Annotated[str, Depends(access.caller)], work: bool = True) -> dict:
    """Reads the Sheet. The GitHub schedule sends work=false, because it drives the worker."""
    return sync_and_work(who) if work else sync.run_sync(who)


@app.post("/api/sheet-edit")
def sheet_was_edited(body: Annotated[dict, Body()]) -> dict:
    """The script behind the Google Sheet calls this after an edit, and every 30 minutes."""
    call = access.read_signed(body)
    return sync_and_work("sheet clock" if call.get("action") == "clock" else "sheet edit")


@app.post("/api/work", dependencies=[Depends(access.caller)])
def work(left: int = 1, run: int | None = None) -> dict:
    """Handles one company, then starts a new request for the next one."""
    result = worker.work_once(run)
    if result["more"] and left > 1:
        start_worker(min(left, JOBS_PER_RUN) - 1, run)
    return result


def sync_and_work(started_by: str, run_id: int | None = None) -> dict:
    result = sync.run_sync(started_by, run_id)
    if result["more"]:
        start_worker(JOBS_PER_RUN, result["run"])
    return result


def start_worker(left: int, run: int | None) -> None:
    """Sends the request and does not wait for the answer, which comes minutes later."""
    try:
        response = httpx.post(
            f"{report.app_url()}/api/work",
            params={"left": left} | ({"run": run} if run else {}),
            headers={"Authorization": f"Bearer {access.worker_token()}"},
            timeout=httpx.Timeout(20, read=3),
        )
        response.raise_for_status()
    except httpx.ReadTimeout:
        pass  # Normal: the worker is busy now.
    except httpx.HTTPError as error:
        # The jobs are safe in the database, and the next scheduled run picks them up.
        log.warning("the next worker did not start: %s", type(error).__name__)
