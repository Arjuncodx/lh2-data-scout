"""Measures how well a model names the kind of a contract sentence. This makes live AI calls.

python evaluation/read_rules.py gemini-3.5-flash-lite 3
"""

import asyncio
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx

from app import extract, llm
from app.evidence import Signal

SENTENCES = Path(__file__).with_name("contract_sentences.csv")


async def read_once(model: str, rows: list[dict]) -> list[str]:
    """The kinds that the model found, one for each sentence."""
    pages = [
        Signal("terms", f"https://company{number}.test/terms", "ok", row["sentence"])
        for number, row in enumerate(rows)
    ]
    call = llm.call_groq if "/" in model else llm.call_gemini
    kinds = ["nothing"] * len(rows)
    # Three sentences at a time, because one answer has room for a limited number of facts.
    async with httpx.AsyncClient(timeout=120) as client:
        for start in range(0, len(rows), 3):
            prompt = f"Company: Acme\n\n{extract.show_documents(pages[start : start + 3])}"
            answer = await call(client, model, extract.SYSTEM, prompt, extract.FoundFacts, False)
            for fact in extract.FoundFacts.model_validate_json(answer).facts:
                if fact.question == "rights" and 0 <= fact.document < 3:
                    kinds[start + fact.document] = fact.rights_rule or "other"
    return kinds


async def main(model: str, times: int) -> None:
    with SENTENCES.open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    runs = [await read_once(model, rows) for _ in range(times)]
    right = 0
    for row, *found in zip(rows, *runs, strict=True):
        hits = found.count(row["expected"])
        right += hits
        if hits < times:
            print(f"{hits}/{times} {row['expected']}: {row['sentence']}\n      {Counter(found)}")
    print(f"{model}: {right} of {len(rows) * times} right")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1))
