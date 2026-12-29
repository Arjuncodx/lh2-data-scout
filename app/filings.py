"""US public companies must describe their data, risks and layoffs to the SEC. We read that too."""

import re

import httpx

from app.evidence import Signal, clean_text, plain_name
from app.feeds import get_json, strip_tags

MAX_PARAGRAPHS = 40
MAX_FILING_TEXT = 40_000
# An annual report has hundreds of pages, so only the paragraphs that can matter are kept.
USEFUL = re.compile(
    r"licens\w* (?:of |our |the )?data|data licens|de-identif|proprietary data|our data\b|datasets?\b"
    r"|own(?:s|ership)? (?:of )?(?:the |our )?data|customer data|training data|patient records"
    r"|layoff|reduction in force|restructuring|going concern|chapter 11|data as a service",
    re.IGNORECASE,
)


async def read_annual_report(client: httpx.AsyncClient, name: str) -> list[Signal]:
    """Returns the useful parts of the newest annual report, or nothing if there is none."""
    listed = await get_json(client, "https://www.sec.gov/files/company_tickers.json")
    matches = {c["cik_str"] for c in listed.values() if plain_name(c["title"]) == plain_name(name)}
    if len(matches) != 1:
        return []  # Not a US public company, or the name is not unique.
    number = matches.pop()
    recent = (await get_json(client, f"https://data.sec.gov/submissions/CIK{number:010d}.json"))[
        "filings"
    ]["recent"]
    for form, folder, document, day in zip(
        recent["form"],
        recent["accessionNumber"],
        recent["primaryDocument"],
        recent["filingDate"],
        strict=True,
    ):
        if form in ("10-K", "20-F"):
            url = (
                f"https://www.sec.gov/Archives/edgar/data/{number}/"
                f"{folder.replace('-', '')}/{document}"
            )
            page = (await client.get(url)).raise_for_status()
            text = useful_paragraphs(page.text)
            status = "ok" if text else "empty"
            detail = f"{form} filed {day}"
            return [Signal("filing", url, status, text, detail, source=f"sec:{number}")]
    return []


def useful_paragraphs(markup: str) -> str:
    markup = re.sub(
        r"<(script|style|ix:header).*?</\1>", " ", markup, flags=re.DOTALL | re.IGNORECASE
    )
    paragraphs = [
        paragraph
        for paragraph in clean_text(strip_tags(markup), limit=None).split("\n")
        if len(paragraph) > 120 and USEFUL.search(paragraph)
    ]
    # The paragraphs that touch most of our topics come first.
    paragraphs.sort(key=lambda p: -len({match.lower() for match in USEFUL.findall(p)}))
    return "\n".join(paragraphs[:MAX_PARAGRAPHS])[:MAX_FILING_TEXT]
