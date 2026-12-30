"""US public companies must tell the SEC about their data, risks and big events. We read that too.

An annual report (10-K, 20-F) is the full picture, but can be a year old. An event report (8-K) is
due within days of a deal, a sale or a bankruptcy, and often names the data, the price and the
limits of a licence.

Other countries: see newest_report() in research.py.
"""

import asyncio
import re
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from typing import NamedTuple

import httpx

from app.evidence import Signal, clean_text, plain_name
from app.feeds import get_json, strip_tags

MAX_PARAGRAPHS = 40
MAX_FILING_TEXT = 40_000
MAX_EVENTS = 6
MAX_EVENT_TEXT = 8_000
MAX_EVENT_AGE = timedelta(days=365)
TROUBLE = "1.03"  # Bankruptcy or receivership.
# A signed contract, a bankruptcy, a sale of assets, the cost of layoffs, and other big news.
# Left out are quarterly results, changes of directors, votes and attachments.
EVENTS = {"1.01", TROUBLE, "2.01", "2.05", "8.01"}
# Sentences that the form itself prints on every event report.
FORM_TEXT = re.compile(
    r"check the appropriate box|emerging growth company|pursuant to the requirements of the"
    r"|securities registered pursuant",
    re.IGNORECASE,
)
# An annual report has hundreds of pages, so only the paragraphs that can matter are kept.
USEFUL = re.compile(
    r"licens\w* (?:of |our |the )?data|data licens|de-identif|proprietary data|our data\b|datasets?\b"
    r"|own(?:s|ership)? (?:of )?(?:the |our )?data|customer data|training data|patient records"
    r"|layoff|reduction in force|restructuring|going concern|chapter 11|data as a service",
    re.IGNORECASE,
)


class Filing(NamedTuple):
    company: int
    form: str
    folder: str
    document: str
    day: str
    items: str


async def read_filings(
    client: httpx.AsyncClient, name: str, today: date | None = None
) -> list[Signal]:
    """The newest annual report and the important events since a year ago, or nothing if none."""
    listed = await get_json(client, "https://www.sec.gov/files/company_tickers.json")
    matches = {c["cik_str"] for c in listed.values() if plain_name(c["title"]) == plain_name(name)}
    if len(matches) != 1:
        return []  # Not a US public company, or the name is not unique.
    number = matches.pop()
    recent = (await get_json(client, f"https://data.sec.gov/submissions/CIK{number:010d}.json"))[
        "filings"
    ]["recent"]
    columns = ("form", "accessionNumber", "primaryDocument", "filingDate", "items")
    filed = [Filing(number, *row) for row in zip(*(recent[c] for c in columns), strict=True)]
    reports = [filing for filing in filed if filing.form in ("10-K", "20-F")][:1]
    oldest = ((today or datetime.now(UTC).date()) - MAX_EVENT_AGE).isoformat()
    events = [
        filing
        for filing in filed
        if filing.form == "8-K" and filing.day > oldest and EVENTS & set(filing.items.split(","))
    ][:MAX_EVENTS]
    found = await asyncio.gather(*(read_filing(client, filing) for filing in reports + events))
    # An event about something else is not worth a line in the dossier.
    return [s for s in found if s.status != "empty" or not s.detail.startswith("8-K")]


async def read_filing(client: httpx.AsyncClient, filing: Filing) -> Signal:
    """One filing that does not open never loses the others."""
    signal = Signal(
        "filing",
        f"https://www.sec.gov/Archives/edgar/data/{filing.company}/"
        f"{filing.folder.replace('-', '')}/{filing.document}",
        "failed",
        detail=f"{filing.form} filed {filing.day}",
        source=f"sec:{filing.company}",
        published_at=datetime.fromisoformat(filing.day).replace(tzinfo=UTC),
    )
    try:
        page = (await client.get(signal.url)).raise_for_status()
    except httpx.HTTPError as error:
        signal.detail += f", did not open ({type(error).__name__})"
        return signal
    if filing.form == "8-K":
        signal.text = event_text(page.text, always=TROUBLE in filing.items.split(","))
    else:
        signal.text = useful_paragraphs(page.text)
    signal.status = "ok" if signal.text else "empty"
    return signal


def paragraphs_of(markup: str) -> list[str]:
    markup = re.sub(
        r"<(script|style|ix:header).*?</\1>", " ", markup, flags=re.DOTALL | re.IGNORECASE
    )
    text = clean_text(strip_tags(markup), limit=None)
    return [paragraph for paragraph in text.split("\n") if len(paragraph) > 120]


def event_text(markup: str, always: bool) -> str:
    """The whole event, because the limits of a deal often stand in a later paragraph."""
    paragraphs = [p for p in paragraphs_of(markup) if not FORM_TEXT.search(p)]
    if not always and not any(USEFUL.search(paragraph) for paragraph in paragraphs):
        return ""
    return "\n".join(paragraphs)[:MAX_EVENT_TEXT]


def useful_paragraphs(markup: str) -> str:
    paragraphs = [p for p in paragraphs_of(markup) if USEFUL.search(p)]
    # The paragraphs that touch most of our topics come first.
    paragraphs.sort(key=lambda p: -len({match.lower() for match in USEFUL.findall(p)}))
    return "\n".join(paragraphs[:MAX_PARAGRAPHS])[:MAX_FILING_TEXT]


def useful_passages(pages: list[str]) -> str:
    """The same for a PDF, which has lines but no paragraphs: a useful sentence and its neighbours."""
    passages = []
    for page in pages:
        sentences = re.split(r"(?<=[.!?])\s+", page.replace("\n", " "))
        hits = [n for n, sentence in enumerate(sentences) if USEFUL.search(sentence)]
        keep = sorted({n + step for n in hits for step in (-1, 0, 1)} & set(range(len(sentences))))
        if keep:
            # A gap is marked, so that two distant sentences never look like one statement.
            text = sentences[keep[0]]
            for before, n in pairwise(keep):
                text += (" " if n == before + 1 else "\n") + sentences[n]
            passages.append(text)
    passages.sort(key=lambda p: -len({match.lower() for match in USEFUL.findall(p)}))
    return "\n".join(passages[:MAX_PARAGRAPHS])[:MAX_FILING_TEXT]
