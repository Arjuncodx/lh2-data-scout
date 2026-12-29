"""Compares the live verdicts with the verdicts that were written down before the first run.

Run: python evaluation/compare.py https://lh2-data-scout.vercel.app
"""

import csv
import sys
from pathlib import Path

import httpx


def main(app: str) -> None:
    found = {company["domain"]: company for company in httpx.get(f"{app}/api/companies").json()}
    text = (Path(__file__).parent / "expected.csv").read_text(encoding="utf-8")
    right = done = 0
    print("| Company | Expected | Agent | Confidence | |\n|---|---|---|---|---|")
    for row in csv.DictReader(text.splitlines()):
        company = found.get(row["website"], {})
        verdict = company.get("verdict") or company.get("status", "not in the Sheet")
        finished = bool(company.get("verdict"))
        same = verdict == row["expected"]
        done, right = done + finished, right + same
        score = f"{company['evidence_score']:.0%}" if finished else ""
        mark = "same" if same else "different" if finished else "waiting"
        print(f"| {row['company']} | {row['expected']} | {verdict} | {score} | {mark} |")
    print(f"\n{right} of {done} finished companies have the expected verdict.")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
