"""The web app: pages for people, addresses for programs, and the doors that start work."""

import asyncio
import json
import logging
import os
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

import httpx
import psycopg
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app import (
    access,
    chat,
    finder,
    llm,
    metrics,
    passages,
    report,
    rules,
    score,
    sheet,
    store,
    sync,
    views,
    worker,
)
from app.passages import Source

JOBS_PER_RUN = 8  # Protects the free hosting and AI limits.
SECONDS_BETWEEN_CLICKS = 120  # Anybody can press the button, so it works only this often.
QUESTIONS_PER_MINUTE = 20  # The chat is open to anybody, and the AI calls are limited.
QUESTIONS_PER_DAY = 400
CHAT_SECONDS = 45
FINDER_SECONDS = 70
MESSAGES = {
    "started": "The agent read the Sheet and is working on what is new. This page updates itself.",
    "nothing": "The agent read the Sheet. Everything in it is already checked.",
    "sheet": "The Google Sheet did not answer. The next scheduled run tries again.",
    "missing": "This company is not in the Sheet any more.",
    "wait": "A run started less than two minutes ago. Please wait a moment.",
}
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data:; "
        "form-action 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
HERE = Path(__file__).parent
log = logging.getLogger(__name__)
app = FastAPI(title="LH2 Data Scout", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"))
BUILT = HERE / "built"  # The React pages. "npm run build" in the folder web makes them.
BUILT.mkdir(exist_ok=True)
app.mount("/built", StaticFiles(directory=BUILT))
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.policies["json.dumps_kwargs"] = {"sort_keys": False}  # Keep our order of questions.


@app.middleware("http")
async def add_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers.update(HEADERS)
    if request.url.path.startswith("/built/assets/"):  # Their names change with their content.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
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


def show(request: Request, page: str, title: str, data: dict) -> HTMLResponse:
    """One HTML page with its data inside, so that React can draw it without asking again."""
    manifest = BUILT / ".vite" / "manifest.json"
    files = json.loads(manifest.read_text())["src/main.tsx"] if manifest.exists() else {}
    return templates.TemplateResponse(
        request,
        "page.html",
        {"title": title, "data": jsonable_encoder(data | {"page": page}), "files": files},
    )


@app.get("/", response_class=HTMLResponse)
def show_companies(request: Request, message: str = "") -> HTMLResponse:
    with store.connect() as conn:
        companies = find_companies(conn)
        runs = store.read_runs(conn, 1)
        example = find_example(conn, companies)
    data = {
        "companies": companies,
        "example": example,
        "message": MESSAGES.get(message),
        "last_run": views.clock(runs[0]["started_at"]) if runs else "",
    }
    return show(request, "home", "LH2 Data Scout", data)


def find_example(conn: psycopg.Connection, companies: list[dict]) -> dict | None:
    """The best proven company, so that the first page explains the work with a real case."""
    proven = [c for c in companies if c["verdict"] in (score.PURSUE, score.EXPLORE)]
    if not proven:
        return None
    best = max(proven, key=lambda c: (c["verdict"] == score.PURSUE, c["evidence_score"]))
    result, facts, sources = find_company(conn, best["id"])
    pages = store.read_pages_of_facts(conn, result["verdict_id"])
    for fact in facts:
        fact["text"] = pages[fact["number"]]
    return views.example(result, facts, sources)


@app.get("/company/{company_id}", response_class=HTMLResponse)
def show_company(request: Request, company_id: int) -> Response:
    with store.connect() as conn:
        make_ready(conn)
        try:
            result, facts, sources = find_company(conn, company_id)
        except HTTPException:
            return RedirectResponse("/?message=missing", status_code=303)
        pages = store.read_pages_of_facts(conn, result["verdict_id"] or 0)
        places = store.read_places(conn, result["verdict_id"] or 0)
    for fact in facts:
        fact["text"] = pages[fact["number"]]
    company = views.company_line(result)
    data = {
        "company": company,
        "dossier": views.dossier(result, facts, sources) if result["verdict_id"] else None,
        "laws": laws(places) if places else None,
        "working": result["status"] in ("queued", "running"),
    }
    word = views.VERDICTS[result["verdict"]]["word"] if result["verdict"] else company["status"]
    return show(request, "company", f"{company['name']}: {word} | LH2 Data Scout", data)


def laws(places: dict) -> dict:
    return {
        "places": places,
        "summary": rules.describe(places),
        "buyers": rules.BUYERS,
        "rules": rules.for_every_buyer(places),
        "read_on": rules.READ_ON,
    }


def make_ready(conn: psycopg.Connection) -> None:
    """New tables after a deployment, once for each process."""
    if not getattr(app.state, "ready", False):
        store.prepare(conn)
        app.state.ready = True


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


@app.get("/scores", response_class=HTMLResponse)
def show_scores(request: Request) -> HTMLResponse:
    """The scorecard: every finished company against the same questions."""
    with store.connect() as conn:
        everyone = {r["company_id"]: r for r in store.read_results(conn)}
        results = {key: r for key, r in everyone.items() if r["verdict_id"]}
        facts = store.read_facts(conn, [r["verdict_id"] for r in results.values()])
    data = {
        "companies": [
            views.company_line(r)
            | {"scores": metrics.our_scores(r, facts.get(r["verdict_id"], []))}
            for r in results.values()
        ],
        "waiting": [
            {"id": key, "name": r["name"]} for key, r in everyone.items() if key not in results
        ],
        "metrics": {
            key: {"name": name, "means": views.MEANINGS[key]}
            for key, name in views.QUESTIONS.items()
        },
        "ready": metrics.READY,
    }
    return show(request, "scores", "Scorecard | LH2 Data Scout", data)


@app.get("/ask", response_class=HTMLResponse)
def show_chat(request: Request, company: int | None = None) -> HTMLResponse:
    """The chat. A link from a company page starts it with that company."""
    with store.connect() as conn:
        companies = find_companies(conn)
    data = {
        "companies": [c for c in companies if c["verdict"]],
        "company": next((c for c in companies if c["id"] == company), None),
        "first_questions": chat.FIRST_QUESTIONS,
        "longest": chat.MAX_QUESTION,
        "buyers": rules.BUYERS,
    }
    return show(request, "ask", "Ask about a company | LH2 Data Scout", data)


@app.get("/find", response_class=HTMLResponse)
def show_finder(request: Request) -> HTMLResponse:
    return show(request, "find", "Find companies | LH2 Data Scout", {"longest": finder.MAX_NEED})


def from_our_page(request: Request) -> None:
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Only our own page can do this")


class Earlier(BaseModel):
    """One question of this visit, and what the chat said."""

    question: Annotated[str, Field(max_length=chat.MAX_QUESTION)]
    answer: Annotated[str, Field(max_length=20_000)] = ""


@app.post("/api/ask", dependencies=[Depends(from_our_page)])
def answer_question(
    question: Annotated[str, Body(min_length=1, max_length=chat.MAX_QUESTION)],
    company: Annotated[int | None, Body()] = None,
    buyer: Annotated[Literal["IN", "US", "EU", "GB", "CN"], Body()] = "IN",
    earlier: Annotated[list[Earlier] | None, Body(max_length=20)] = None,
) -> dict:
    """One answer of the chat."""
    earlier = earlier or []
    with store.connect() as conn:
        make_ready(conn)
        results = list({r["company_id"]: r for r in store.read_results(conn)}.values())
        chosen = chat.find_companies(question, results)
        if not chosen and earlier:
            before = chat.find_companies(earlier[-1].question, results)
            chosen = before if len(before) > 1 else []  # "Which of the two is better?"
        chosen = chosen or [r for r in results if r["company_id"] == company]
        result = chosen[0] if len(chosen) == 1 else None
        view = {"company": views.company_line(result) if result else None}
        finished = result and result["verdict_id"]
        short = {"kind": "busy"}
        if finished and chat.is_only_a_name(question, result):
            short = {"kind": "insights", "next_questions": chat.FIRST_QUESTIONS}
        if not store.may_ask(conn, QUESTIONS_PER_MINUTE, QUESTIONS_PER_DAY):
            return view | short
    about_law = bool(rules.LEGAL.search(question))
    # Outside the block above: this can take a while, and only once for each verdict.
    places = worker.find_places(result["company_id"]) if about_law and finished else None
    with store.connect() as conn:
        wanted = [] if result else [r["verdict_id"] for r in results if r["verdict_id"]]
        sources = [chat.list_source(results, store.read_facts(conn, wanted)), *chat.help_sources()]
        for one in chosen:
            facts = pages = []
            if one["verdict_id"]:
                facts = store.read_facts(conn, [one["verdict_id"]])[one["verdict_id"]]
                pages = store.read_texts(conn, one["job_id"])
            sources += chat.research_sources(question, one, facts, pages, len(chosen))
    if about_law:
        buyer = rules.buyer_in(question, places, buyer)
        found = rules.check(places, buyer) if places else rules.all_rules(buyer)
        if places:
            # The list of laws comes from code, so no AI can forget one of them.
            view["laws"] = {
                "goes_to": rules.BUYERS[buyer],
                "rules": [asdict(rule) for rule in found],
            }
            page = f"{report.app_url()}/company/{result['company_id']}#laws"
            sources.append(Source("Data law", page, rules.describe(places), ours=True))
        sources += chat.law_sources(found, buyer)
    about = ", ".join(one["name"] for one in chosen) or "all researched companies"
    talk = [(turn.question, turn.answer) for turn in earlier]
    try:
        said = asyncio.run(
            asyncio.wait_for(chat.answer(question, about, sources, talk), CHAT_SECONDS)
        )
    except (llm.LLMUnavailable, TimeoutError):
        if "laws" in view:
            return view | {"kind": "answer", "next_questions": chat.FIRST_QUESTIONS}
        return view | short
    said["proof"] = [show_proof(item) for item in said["proof"]]
    return view | {"kind": "answer"} | said


@app.post("/api/find", dependencies=[Depends(from_our_page)])
def find_new_companies(
    need: Annotated[str, Body(min_length=3, max_length=finder.MAX_NEED, embed=True)],
) -> dict:
    """Companies that may hold the described data. Nothing is saved: a person picks from them."""
    with store.connect() as conn:
        make_ready(conn)
        if not store.may_ask(conn, QUESTIONS_PER_MINUTE, QUESTIONS_PER_DAY):
            raise HTTPException(429, "Too many questions at the moment")
        known = {r["domain"]: r["company_id"] for r in store.read_results(conn) if r["domain"]}
    try:
        return asyncio.run(asyncio.wait_for(finder.suggest(need, known), FINDER_SECONDS))
    except (llm.LLMUnavailable, TimeoutError) as error:
        raise HTTPException(503, "The free AI limit is reached") from error


@app.post("/api/metric", dependencies=[Depends(from_our_page)])
def measure_company(
    company: Annotated[int, Body()],
    name: Annotated[str, Body(min_length=3, max_length=metrics.MAX_NAME)],
    means: Annotated[str, Body(max_length=metrics.MAX_MEANING)] = "",
) -> dict:
    """One company against a metric that a visitor made. Nothing about it is saved."""
    with store.connect() as conn:
        make_ready(conn)
        result, facts, _ = find_company(conn, company)
        if not result["verdict_id"]:
            raise HTTPException(404, "The research of this company is not finished")
        if not store.may_ask(conn, QUESTIONS_PER_MINUTE, QUESTIONS_PER_DAY):
            raise HTTPException(429, "Too many questions at the moment")
        pages = store.read_texts(conn, result["job_id"])
    sources = [
        passages.Source(fact["kind"], fact["url"], fact["quote"])
        for fact in facts
        if not fact["struck"]
    ] + passages.best_passages(f"{name} {means}", pages)
    try:
        return asyncio.run(
            asyncio.wait_for(metrics.measure(result["name"], name, means, sources), CHAT_SECONDS)
        )
    except (llm.LLMUnavailable, TimeoutError) as error:
        raise HTTPException(503, "The free AI limit is reached") from error


def show_proof(item: dict) -> dict:
    source, quote = item["source"], item["quote"]
    place = source.label if source.ours else views.KINDS[source.label]
    return {
        "quote": quote,
        "ours": source.ours,
        "place": f"{place}: {source.note.split(',')[0]}" if source.note else place,
        "link": source.url if source.ours else views.link_to_quote(source.url, quote),
    }


@app.post("/api/companies/{company_id}/laws", dependencies=[Depends(from_our_page)])
def check_laws(company_id: int) -> dict:
    """The laws to look at. Uses an AI the first time, and the saved answer after that."""
    with store.connect() as conn:
        make_ready(conn)
        result, _, _ = find_company(conn, company_id)
        if not result["verdict_id"]:
            raise HTTPException(404, "The research of this company is not finished")
        saved = store.read_places(conn, result["verdict_id"])
        if not saved and not store.may_ask(conn, QUESTIONS_PER_MINUTE, QUESTIONS_PER_DAY):
            raise HTTPException(429, "Too many questions at the moment")
    places = saved or worker.find_places(company_id)
    if places is None:
        raise HTTPException(503, "The free AI limit is reached")
    return laws(places)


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
