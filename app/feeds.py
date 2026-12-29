"""Signals from outside the company's website: public job boards and news."""

import asyncio
import html
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote, urlsplit

import httpx

from app.evidence import Signal, clean_text, mentions, plain_name

MAX_JOBS = 6
NEWS_SECONDS = 15  # A refusal of GDELT alone takes 12.
NEWS_PAUSE = 6  # GDELT allows one question every five seconds.
MAX_NEWS_AGE = timedelta(days=730)
BOARDS = {
    "greenhouse": re.compile(
        r"greenhouse\.io/(?:embed/job_(?:board|app)(?:/js)?/?\?(?:[^#]*&)?for=|(?!embed))([\w-]+)"
    ),
    "lever": re.compile(r"jobs(?:\.eu)?\.lever\.co/([\w.-]+)"),
    "ashby": re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)"),
}
# Job titles most likely to say something about data, rights or licensing.
USEFUL_TITLE = re.compile(
    r"\bdata\b|machine learning|\bai\b|privacy|legal|counsel|complian|partner|licens|clinical"
    r"|medical|record|content|annotat|governance|security|research",
    re.IGNORECASE,
)


async def read_jobs(
    client: httpx.AsyncClient, name: str, domain: str, addresses: list[str]
) -> list[Signal]:
    """Finds the company's job board through its own links, or by guessing and checking the name."""
    boards = {
        (provider, unquote(match[1]))
        for address in addresses
        for provider, pattern in BOARDS.items()
        if (match := pattern.search(address))
    }
    linked = bool(boards)
    if not linked:
        boards = {(provider, domain.split(".")[0]) for provider in BOARDS}
    for provider, token in sorted(boards):
        try:
            jobs = await READERS[provider](client, token)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            continue
        if jobs and (linked or mentions(name, jobs[0]["company"])):
            return make_job_signals(provider, token, jobs)
    return [Signal("jobs", "", "empty", detail="no public job board found")]


def make_job_signals(provider: str, token: str, jobs: list[dict]) -> list[Signal]:
    jobs.sort(key=lambda job: not USEFUL_TITLE.search(job["title"]))
    return [
        Signal(
            "jobs",
            job["url"],
            "ok",
            clean_text(f"{job['title']}\n{job['text']}")[:6_000],
            detail=f"{len(jobs)} open jobs on {provider.title()}",
            # Every post comes from the same company board, so they are one source.
            source=f"{provider}:{token}",
        )
        for job in jobs[:MAX_JOBS]
    ]


async def get_json(client: httpx.AsyncClient, url: str, **params):
    response = await client.get(url, params=params or None)
    response.raise_for_status()
    return response.json()


async def read_greenhouse(client: httpx.AsyncClient, token: str) -> list[dict]:
    base = f"https://boards-api.greenhouse.io/v1/boards/{quote(token)}"
    listed = (await get_json(client, f"{base}/jobs"))["jobs"]
    listed.sort(key=lambda job: not USEFUL_TITLE.search(job["title"]))
    # The full list can be many megabytes, so only the useful posts are read in full.
    full = await asyncio.gather(
        *(get_json(client, f"{base}/jobs/{job['id']}") for job in listed[:MAX_JOBS])
    )
    texts = {job["id"]: strip_tags(html.unescape(job["content"])) for job in full}
    return [
        {
            "title": job["title"],
            "url": job["absolute_url"],
            "text": texts.get(job["id"], ""),
            "company": job.get("company_name", ""),
        }
        for job in listed
    ]


async def read_lever(client: httpx.AsyncClient, token: str) -> list[dict]:
    listed = await get_json(client, f"https://api.lever.co/v0/postings/{quote(token)}?mode=json")
    return [
        {
            "title": job["text"],
            "url": job["hostedUrl"],
            "text": job.get("descriptionPlain", ""),
            "company": job.get("descriptionPlain", ""),
        }
        for job in listed
    ]


async def read_ashby(client: httpx.AsyncClient, token: str) -> list[dict]:
    answer = await get_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{quote(token)}")
    return [
        {
            "title": job["title"],
            "url": job["jobUrl"],
            "text": job.get("descriptionPlain", ""),
            "company": job.get("descriptionPlain", ""),
        }
        for job in answer["jobs"]
    ]


READERS = {"greenhouse": read_greenhouse, "lever": read_lever, "ashby": read_ashby}


def strip_tags(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</(p|li|h\d|div)>", "\n", markup)))


async def find_news(client: httpx.AsyncClient, name: str) -> list[Signal]:
    """Headlines that carry the name. An AI decides later which are about this company.

    A search that did not answer is reported, because "no news" and "nobody looked" are different.
    """
    searches = {"Hacker News": search_hacker_news, "GDELT": search_gdelt}
    answers = await asyncio.gather(*(ask_twice(s, client, name) for s in searches.values()))
    unique: dict[str, Signal] = {}
    for signal in (signal for found in answers if found for signal in found):
        if mentions(name, signal.text):
            unique.setdefault(plain_name(signal.text), signal)
    silent = [site for site, found in zip(searches, answers, strict=True) if found is None]
    if silent:
        # GDELT refuses often. Only if nobody answered do we know nothing about the news.
        status = "failed" if len(silent) == len(searches) else "empty"
        detail = f"{' and '.join(silent)} did not answer"
        return [*unique.values(), Signal("news", "", status, detail=detail)]
    return list(unique.values())


async def ask_twice(search, client: httpx.AsyncClient, name: str) -> list[Signal] | None:
    for pause in (NEWS_PAUSE, None):
        try:
            return await asyncio.wait_for(search(client, name), NEWS_SECONDS)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError):
            if pause is not None:
                await asyncio.sleep(pause)
    return None


async def search_hacker_news(client: httpx.AsyncClient, name: str) -> list[Signal]:
    oldest = int((datetime.now(UTC) - MAX_NEWS_AGE).timestamp())
    answer = await get_json(
        client,
        "https://hn.algolia.com/api/v1/search",
        query=f'"{name}"',
        tags="story",
        numericFilters=f"created_at_i>{oldest},points>5",
        hitsPerPage=40,
    )
    return [
        news_signal(
            story.get("url") or f"https://news.ycombinator.com/item?id={story['objectID']}",
            story["title"],
            "found through Hacker News",
            datetime.fromisoformat(story["created_at"]),
        )
        for story in answer["hits"]
    ]


async def search_gdelt(client: httpx.AsyncClient, name: str) -> list[Signal]:
    """An open database of world news. It limits visitors often, so one refusal is normal."""
    answer = await get_json(
        client,
        "https://api.gdeltproject.org/api/v2/doc/doc",
        query=f'"{name}" sourcelang:english',
        mode="artlist",
        format="json",
        sort="hybridrel",
        timespan="12m",
        maxrecords=40,
    )
    return [
        news_signal(
            article["url"],
            article["title"],
            f"found through GDELT, {article['domain']}",
            datetime.strptime(article["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC),
        )
        for article in answer.get("articles", [])
    ]


def news_signal(url: str, headline: str, found: str, published: datetime) -> Signal:
    publisher = (urlsplit(url).hostname or "").removeprefix("www.")
    return Signal(
        "news",
        url,
        "ok",
        clean_text(headline),
        detail=found,
        source=f"news:{publisher}",
        published_at=published,
    )
