"""Runs the four hosting checks. Usage: python scripts/check_hosting.py https://YOUR-APP.vercel.app

Checks 1 to 3 run by default. Check 4 needs a quiet spell first, so ask for it with: --check 4
"""

import argparse
import base64
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "hosting-test-output"


def read_token() -> str:
    token = os.environ.get("HOSTING_TEST_TOKEN", "")
    env_file = ROOT / ".env"
    if not token and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("HOSTING_TEST_TOKEN="):
                token = line.split("=", 1)[1].strip()
    if not token:
        raise SystemExit("HOSTING_TEST_TOKEN is missing from .env")
    return token


class Host:
    def __init__(self, url: str, token: str):
        parts = urlsplit(url)
        if parts.scheme != "https" and parts.hostname not in {"localhost", "127.0.0.1"}:
            raise SystemExit("Use an https:// address, so the token is never sent in the open")
        self.base = f"{parts.scheme}://{parts.netloc}"
        self.token = token

    def call(self, path: str, method: str = "GET", timeout: float = 300) -> dict:
        request = urllib.request.Request(
            self.base + path, method=method, headers={"Authorization": f"Bearer {self.token}"}
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                text = response.read().decode(errors="replace")
            body = json.loads(text)
        except urllib.error.HTTPError as error:
            text = error.read(300).decode(errors="replace")
            body = {"ok": False, "http_status": error.code, "error": text}
        except json.JSONDecodeError:
            body = {"ok": False, "error": "this address did not answer like our app; is it right?"}
        body["total_seconds_seen_by_caller"] = round(time.monotonic() - started, 1)
        return body


def check_browser(host: Host, site: str) -> dict:
    result = host.call(f"/test/browser?site={site}")
    image = result.pop("screenshot_base64", None)
    if image:
        OUTPUT.mkdir(exist_ok=True)
        path = OUTPUT / f"{site}.jpg"
        path.write_bytes(base64.b64decode(image))
        result["saved_to"] = str(path.relative_to(ROOT))
    return result


def check_disconnect(host: Host, seconds: int = 20) -> dict:
    run_id = uuid.uuid4()
    host.call("/")  # Wake the app, so we hang up during the work and not during start-up.
    try:
        host.call(f"/test/disconnect/{run_id}?seconds={seconds}", method="POST", timeout=6)
        return {"ok": False, "result": "the server answered before we could hang up"}
    except TimeoutError:
        pass
    except urllib.error.URLError as error:
        if not isinstance(error.reason, TimeoutError):
            raise
    # Stay silent until the work is overdue. Calling early could wake a paused server
    # and hide the very problem this check looks for.
    time.sleep(seconds + 8)
    return host.call(f"/test/disconnect/{run_id}")


def show(name: str, result: dict) -> bool:
    passed = result.pop("ok", False)
    print(f"\n[{'PASS' if passed else 'FAIL'}] {name}")
    for key, value in result.items():
        print(f"    {key}: {value}")
    return passed


def run_check(host: Host, number: int) -> bool:
    if number == 1:
        simple = show("1. Browser, simple page", check_browser(host, "simple"))
        return show("1. Browser, heavy page", check_browser(host, "heavy")) and simple
    if number == 2:
        print("\nCheck 2 takes two minutes...")
        return show("2. A request can run for 120 seconds", host.call("/test/long?seconds=120"))
    if number == 3:
        return show("3. Work continues after the caller hangs up", check_disconnect(host))
    return show("4. Cold start and sleeping database", host.call("/test/cold"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--check", type=int, choices=[1, 2, 3, 4], help="run only this check")
    args = parser.parse_args()
    host = Host(args.url, read_token())
    if args.check:
        return 0 if run_check(host, args.check) else 1

    # Check 3 runs alone: any other open request would keep the server awake and fake a pass.
    third = run_check(host, 3)
    with ThreadPoolExecutor() as pool:
        others = list(pool.map(lambda number: run_check(host, number), [1, 2]))
    return 0 if third and all(others) else 1


if __name__ == "__main__":
    raise SystemExit(main())
