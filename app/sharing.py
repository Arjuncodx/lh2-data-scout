"""Public traces of data that a company shared before: research papers and open datasets.

Both sources offer a free interface for programs, and both are only hints. Researchers who used a
company's data prove no right to license it, and an open dataset makes that data less scarce.

Read on 30 December 2026 and left out: Datarade refuses bots. The terms of AWS, of Snowflake's site
and of Kaggle forbid automated reading. OpenAlex gives only a small budget without a key, which all
visitors behind one address share. A company that sells on a marketplace usually says so on its own
website, and we read that.
"""

import re

import httpx

from app.evidence import Signal, clean_text, mentions, plain_name
from app.feeds import get_json, strip_tags

PAPERS, DATASETS = "papers", "datasets"
MAX_PAPERS = 4
MAX_DATASETS = 4
MAX_ABSTRACT = 3_000
DATA = r"(?:data(?:base|sets?)?|claims|records|registry|repository|imagery|recordings)"
ACCOUNT = re.compile(r"^https?://(?:www\.)?huggingface\.co/(?:datasets/)?([\w.-]+)")
# Pages of Hugging Face itself, which are no accounts.
NOT_AN_ACCOUNT = {
    "blog", "chat", "collections", "datasets", "docs", "enterprise", "join", "learn", "login",
    "models", "organizations", "papers", "pricing", "privacy", "spaces", "tasks", "terms-of-service",
}  # fmt: skip


async def find_papers(client: httpx.AsyncClient, name: str, domain: str) -> list[Signal]:
    """Newest papers whose summary says that they used data of exactly this company."""
    words = plain_name(name)
    brand = name.split()[0].strip(",.")
    query = (
        f'"{words}" AND ABSTRACT:"{brand}" AND '
        "(ABSTRACT:data OR ABSTRACT:database OR ABSTRACT:dataset OR ABSTRACT:records) sort_date:y"
    )
    answer = await get_json(
        client,
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        query=query,
        format="json",
        resultType="core",
        pageSize=25,
    )
    found = []
    for paper in answer["resultList"]["result"]:
        summary = clean_text(strip_tags(paper.get("abstractText", "")))[:MAX_ABSTRACT]
        if not used_data_of(name, domain, summary, paper.get("affiliation", "")):
            continue
        found.append(
            Signal(
                PAPERS,
                f"https://europepmc.org/article/{paper['source']}/{paper['id']}",
                "ok",
                f"{clean_text(strip_tags(paper['title']))}\n{summary}",
                detail="found through Europe PMC",
                # One search in one library, so ten papers are not ten independent sources.
                source=f"papers:{domain}",
            )
        )
    return found[:MAX_PAPERS] or [
        Signal(PAPERS, "", "empty", detail="no paper names data of exactly this company")
    ]


def used_data_of(name: str, domain: str, summary: str, about_authors: str) -> bool:
    """True only if the paper is surely about this company. "Proton data" is physics."""
    everything = f"{summary} {about_authors}"
    several_words = len(plain_name(name).split()) > 1
    if not (several_words and mentions(name, everything)) and domain not in everything.lower():
        return False
    full = re.escape(name)
    brand = re.escape(name.split()[0].strip(",."))
    called = rf"(?:{full}|{brand})"
    # With a capital letter, and with the word for data right beside the name.
    said = re.compile(
        rf"\b{DATA}\b[^.]{{0,40}}\b(?:from|by|of)\s+(?:the\s+)?{called}\b"
        rf"|\b{called}(?:'s|’s)?\s+(?:[\w-]+\s+){{0,3}}{DATA}\b"
    )
    return bool(said.search(summary))


async def find_datasets(
    client: httpx.AsyncClient, name: str, domain: str, links: list[str]
) -> list[Signal]:
    """Datasets that this company gives away. Only its own account counts: its website links to it."""
    accounts = {
        match[1]
        for link in links
        if (match := ACCOUNT.match(link)) and match[1].lower() not in NOT_AN_ACCOUNT
    }
    ours = {squeeze(name), squeeze(domain.split(".")[0])}
    mine = sorted(account for account in accounts if squeeze(account) in ours)
    if not mine:
        return [
            Signal(DATASETS, "", "empty", detail="its website links to no account for datasets")
        ]
    listed = await get_json(
        client,
        "https://huggingface.co/api/datasets",
        author=mine[0],
        sort="downloads",
        limit=20,
        full="true",
    )
    found = [dataset_signal(mine[0], dataset) for dataset in listed if is_open(dataset)]
    return found[:MAX_DATASETS] or [
        Signal(DATASETS, "", "empty", detail="its account has no open dataset")
    ]


def squeeze(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", plain_name(text))


def is_open(dataset: dict) -> bool:
    """Free for everybody. Without a licence, or after a request, it is not."""
    has_licence = bool((dataset.get("cardData") or {}).get("license"))
    return has_licence and not dataset.get("gated") and not dataset.get("private")


def dataset_signal(account: str, dataset: dict) -> Signal:
    licence = dataset["cardData"]["license"]
    if isinstance(licence, list):
        licence = ", ".join(licence)
    text = clean_text(dataset.get("description") or "")
    return Signal(
        DATASETS,
        f"https://huggingface.co/datasets/{dataset['id']}",
        "ok",
        f"{dataset['id']}\nLicence: {licence}. Everybody can download it.\n{text}"[:MAX_ABSTRACT],
        detail="open dataset on Hugging Face",
        source=f"datasets:{account}",
    )
