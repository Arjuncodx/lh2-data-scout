import os
import uuid

import psycopg
import pytest
from psycopg import sql

from app import sheet, store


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
            conn.execute(store.SCHEMA)
            yield conn
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


class FakeSheet:
    """Behaves like apps_script/Code.gs, which has its own tests."""

    def __init__(self):
        self.rows: list[dict[str, str]] = []
        self.writes: list[dict] = []
        self.write_error = ""

    def add(self, company: str, website: str = "") -> dict[str, str]:
        row = {"Company": company, "Website": website, "Status": "", "Row ID": ""}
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


@pytest.fixture
def fake_sheet(monkeypatch):
    fake = FakeSheet()
    monkeypatch.setattr(sheet, "read", fake.read)
    monkeypatch.setattr(sheet, "write", fake.write)
    return fake
