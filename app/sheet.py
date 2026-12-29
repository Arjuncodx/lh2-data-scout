"""Talks to the Google Sheet through our signed Apps Script (apps_script/Code.gs)."""

import hashlib
import hmac
import json
import os
import time

import httpx

TRIES = 3
TIMEOUT_SECONDS = 35
ROWS_PER_WRITE = 100


class SheetError(Exception):
    """The Sheet could not be read or written. The message is safe to show."""


def read() -> list[dict[str, str]]:
    """Every row that has a company. New and copied rows get their Row ID here."""
    return _call({"action": "read"})["rows"]


def write(updates: dict[str, dict[str, str]]) -> set[str]:
    """Writes {row ID: {column: text}} and returns the row IDs confirmed as written."""
    items = [{"id": row_id, "values": values} for row_id, values in updates.items()]
    written: set[str] = set()
    for start in range(0, len(items), ROWS_PER_WRITE):
        batch = items[start : start + ROWS_PER_WRITE]
        written.update(_call({"action": "write", "updates": batch})["written"])
    return written


def _call(request: dict) -> dict:
    payload = json.dumps(request)
    problem = ""
    for attempt in range(TRIES):
        time.sleep(attempt)
        try:
            # Google answers a POST with a redirect to the page that holds the result.
            response = httpx.post(
                os.environ["SHEET_SCRIPT_URL"],
                json=_sign(payload),
                follow_redirects=True,
                timeout=TIMEOUT_SECONDS,
            )
            answer = response.json()
        except (httpx.HTTPError, ValueError) as error:
            problem = f"no usable answer ({type(error).__name__})"
            continue
        if answer.get("ok"):
            return answer
        problem = str(answer.get("error"))
        if problem == "unauthorized":
            break
    raise SheetError(f"Google Sheet: {problem}")


def _sign(payload: str) -> dict:
    timestamp = int(time.time())
    secret = os.environ["SHEET_SCRIPT_SECRET"].encode()
    signature = hmac.new(secret, f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return {"timestamp": timestamp, "payload": payload, "signature": signature}
