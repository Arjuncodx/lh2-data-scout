import asyncio
import contextlib
import os
import re
import uuid

import psycopg
import pytest
from psycopg import sql

from app import collect, llm, safety, sheet, store
from app.evidence import Signal


@pytest.fixture
def database(monkeypatch):
    """A real Postgres, with an empty schema of its own for every test."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    name = f"test_{uuid.uuid4().hex}"
    schema = sql.Identifier(name)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        monkeypatch.setenv("DATABASE_URL", f"{url}?options=-csearch_path%3D{name}")
        with store.connect() as conn:
            store.prepare(conn)
            yield conn
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


COLUMNS = (
    "Status",
    "Verdict",
    "Confidence",
    "Why",
    "Evidence",
    "Follow-up question",
    "Environment fit",
    "LH2 priority",
    "Last checked",
    "Dossier link",
)


class FakeSheet:
    """Behaves like apps_script/Code.gs, which has its own tests."""

    def __init__(self):
        self.rows: list[dict[str, str]] = []
        self.writes: list[dict] = []
        self.write_error = ""
        self.history: dict[str, list[str]] = {}

    def add(self, company: str, website: str = "") -> dict[str, str]:
        row = {"Company": company, "Website": website, "Row ID": ""} | dict.fromkeys(COLUMNS, "")
        self.rows.append(row)
        return row

    def read(self) -> list[dict[str, str]]:
        seen: set[str] = set()
        for row in self.rows:
            if not row["Row ID"] or row["Row ID"] in seen:
                row["Row ID"] = str(uuid.uuid4())
            seen.add(row["Row ID"])
        return [dict(row) for row in self.rows]

    def write(self, updates: dict[str, dict[str, str]]) -> set[str]:
        if self.write_error:
            raise sheet.SheetError(self.write_error)
        self.writes.append(updates)
        found = [row for row in self.rows if row["Row ID"] in updates]
        for row in found:
            row.update(updates[row["Row ID"]])
        return {row["Row ID"] for row in found}

    def write_history(self, runs: list[list[str]]) -> None:
        self.history |= {run[0]: run for run in runs}


@pytest.fixture
def fake_sheet(monkeypatch):
    fake = FakeSheet()
    monkeypatch.setattr(sheet, "read", fake.read)
    monkeypatch.setattr(sheet, "write", fake.write)
    monkeypatch.setattr(sheet, "write_history", fake.write_history)
    return fake


@pytest.fixture
def saved_ai(monkeypatch):
    """Plays back saved answers, by the kind of answer. Tests never call a real AI."""
    answers: dict[str, dict | Exception] = {}
    asked: list[tuple[str, str]] = []

    async def ask(models, system, prompt, shape, think=False, once=False):
        asked.append((shape.__name__, prompt))
        answer = answers.get(shape.__name__, llm.LLMUnavailable("no saved answer"))
        if isinstance(answer, Exception):
            raise answer
        return shape.model_validate(answer), models[0]

    monkeypatch.setattr(llm, "ask", ask)
    ask.answers, ask.asked = answers, asked
    return ask


@pytest.fixture
async def test_site(monkeypatch):
    """A real local web server. The proxy sends every *.test address to it, and nothing else."""
    pages: dict[str, tuple[int, dict[str, str], str]] = {}

    async def serve(reader, writer):
        with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            host = re.search(r"(?im)^host: ([^\s:]+)", head)[1]
            status, headers, body = pages.get(host + head.split(" ")[1], (404, {}, "nothing here"))
            headers = {"Content-Type": "text/html; charset=utf-8"} | headers
            lines = [f"HTTP/1.1 {status} X", *(f"{k}: {v}" for k, v in headers.items())]
            answer = body.encode()
            lines += [f"Content-Length: {len(answer)}", "Connection: close", "", ""]
            writer.write("\r\n".join(lines).encode() + answer)
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    connect = safety.SafeProxy._connect

    async def connect_to_tests(self, host, wanted_port):
        if host.endswith(".test") and wanted_port == 80:
            return await asyncio.open_connection("127.0.0.1", port)
        return await connect(self, host, wanted_port)

    monkeypatch.setattr(safety.SafeProxy, "_connect", connect_to_tests)
    yield pages
    server.close()


HOLDS = "Our clinics have recorded 1.2 million consultations since 2011"
OWNS = "We license our de-identified recordings to approved research partners"


@pytest.fixture
def web(monkeypatch):
    """The pages each website shows. An exception means that reading it crashes."""
    sites: dict[str, list[Signal] | Exception] = {}
    visits: list[str] = []

    async def fake_collect(name, domain):
        visits.append(domain)
        if isinstance(sites[domain], Exception):
            raise sites[domain]
        return collect.Findings("A clinic group.", sites[domain])

    monkeypatch.setattr(collect, "collect", fake_collect)
    sites["acme.com"] = [
        Signal("website", "https://acme.com/", "ok", HOLDS, screenshot=b"jpeg"),
        Signal("terms", "https://acme.com/terms", "ok", OWNS),
        Signal("news", "", "empty"),
    ]
    sites["dead.com"] = [Signal("website", "https://dead.com/", "failed", detail="no such site")]
    return sites, visits


@pytest.fixture
def clever_ai(saved_ai):
    def fact(quote, question):
        return {
            "document": 0, "question": question, "direction": "for", "strength": "strong",
            "asset": "own_operations", "origin": "own_operations", "event_date": None,
            "rights_rule": "may_license_records" if question == "rights" else None,
            "quote": quote, "claim": f"about {question}",
        }  # fmt: skip

    saved_ai.answers |= {
        "FoundFacts": {"facts": [fact(HOLDS, "data"), fact(OWNS, "rights")]},
        "Doubts": {"doubts": [], "unproven": []},
        "Judgment": {
            "verdict": "PURSUE",
            "what_they_have": "It owns recordings.",
            "who_can_license_it": "It can.",
            "recommendation": "Write to them.",
            "ai_training": {"answer": "not stated", "facts": []},
            "reasons": [{"text": "It owns them", "facts": [1, 2]}],
            "data_assets": [],
            "licensing_route": [1, 2],
            "follow_up_question": "Which recordings?",
            "would_change_my_mind": [],
            "environment": {"answer": "no", "reason": "No software.", "facts": [1]},
            "lh2_match": {
                "field": {"answer": "medical", "facts": [1]},
                "records": {"answer": "yes", "facts": [1]},
                "company": {"answer": "yes", "facts": [1]},
                "unsold": {"answer": "unknown", "facts": []},
                "scale": {"answer": "yes", "facts": [1]},
                "example": 6,
                "why_similar": "Both are records of patients.",
            },
        },
    }
    return saved_ai
