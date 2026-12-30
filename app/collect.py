"""Collects every signal for one company. One broken source never stops the others."""

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Coroutine
from dataclasses import dataclass, field

import httpx
from playwright.async_api import async_playwright

from app import feeds, filings, llm, research, sharing
from app.evidence import Signal, mentions
from app.pages import BOT_NAME, MAX_REPORT_BYTES, SiteReader, same_site
from app.safety import SafeProxy

SITE_SECONDS = 110
FEED_SECONDS = 40
MAX_BYTES = 15_000_000
# The kind of source, and what the dossier says about it when nobody answers.
NO_NEWS_SEARCH = "news: the news search did not answer"
NO_FILINGS = "filing: the SEC did not answer"
NO_JOBS = "jobs: job boards did not answer"
NO_PAPERS = "papers: the library of papers did not answer"
NO_DATASETS = "datasets: the dataset library did not answer"


class TooLarge(httpx.HTTPError):
    pass


@dataclass
class Findings:
    identity: str = ""
    signals: list[Signal] = field(default_factory=list)
    needs_plan: bool = False  # The home page is open, and no AI has chosen the pages to read yet.


@contextlib.asynccontextmanager
async def safe_client(proxy_url: str) -> AsyncIterator[httpx.AsyncClient]:
    async def limit_size(response: httpx.Response) -> None:
        is_pdf = "pdf" in response.headers.get("content-type", "")
        most = MAX_REPORT_BYTES if is_pdf else MAX_BYTES
        if int(response.headers.get("content-length") or 0) > most:
            raise TooLarge("the answer is too large")

    # Some public services ask bots for a contact. It is a setting, so it is never in the code.
    contact = os.environ.get("BOT_CONTACT", "")
    async with httpx.AsyncClient(
        proxy=proxy_url,
        headers={"User-Agent": f"{BOT_NAME}/1.0 {contact}".strip()},
        follow_redirects=True,
        timeout=20,
        trust_env=False,
        event_hooks={"response": [limit_size]},
    ) as client:
        yield client


async def collect(name: str, domain: str) -> Findings:
    async with SafeProxy() as proxy, safe_client(proxy.url) as client:
        headlines = asyncio.create_task(
            within(FEED_SECONDS, feeds.find_news(client, name), NO_NEWS_SEARCH)
        )
        filing = asyncio.create_task(
            within(FEED_SECONDS, filings.read_filings(client, name), NO_FILINGS)
        )
        papers = asyncio.create_task(
            within(FEED_SECONDS, sharing.find_papers(client, name, domain), NO_PAPERS)
        )
        findings, reader = await read_web(client, proxy.url, name, domain, headlines, filing)
        # The site comes first, because it links to the company's own job board.
        addresses = [*reader.links, *reader.embeds] if reader else []
        for found in await asyncio.gather(
            within(FEED_SECONDS, feeds.read_jobs(client, name, domain, addresses), NO_JOBS),
            within(
                FEED_SECONDS, sharing.find_datasets(client, name, domain, addresses), NO_DATASETS
            ),
            papers,
            filing,
        ):
            findings.signals += found
    findings.signals += [signal for signal in await headlines if signal.status != "ok"]
    if not any(signal.kind == "news" for signal in findings.signals):
        count = len(await headlines)
        detail = f"{count} headlines with this name, none useful" if count else "no headlines found"
        findings.signals.append(Signal("news", "", "empty", detail=detail))
    return findings


async def read_web(
    client: httpx.AsyncClient,
    proxy_url: str,
    name: str,
    domain: str,
    headlines: asyncio.Task,
    filing: asyncio.Task,
) -> tuple[Findings, SiteReader | None]:
    """The website and the news, in two rounds. Whatever is finished in time is kept."""
    findings, reader = Findings(), None
    problem = ""
    try:
        async with async_playwright() as playwright:
            # /dev/shm is tiny in most containers; without the first flag big pages crash.
            browser = await playwright.chromium.launch(
                args=[
                    "--disable-dev-shm-usage",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ],
                proxy={"server": proxy_url},
            )
            try:
                async with (
                    asyncio.timeout(SITE_SECONDS),
                    SiteReader(browser, client, proxy_url) as r,
                ):
                    reader = r
                    await research_site(reader, findings, name, domain, headlines, filing)
            finally:
                await browser.close()
    except llm.LLMUnavailable:
        raise  # The company waits for the AI. Guessing which pages matter would be worse.
    except Exception as error:  # noqa: BLE001 - a crash must not lose the pages we already have.
        problem = type(error).__name__
    if findings.needs_plan:
        # A busy AI used up the time of the website. A home page alone gives a wrong verdict, so
        # the company waits, as it does when no AI answers at all.
        raise llm.LLMUnavailable(f"no reading plan in time ({problem})")
    findings.signals = reader.signals if reader else []
    refuse_other_companies(findings.signals, name, domain)
    if problem or not findings.signals:
        late = findings.signals and problem == "TimeoutError"
        detail = "time ran out before every page was read" if late else problem or "not read"
        address = "" if late else f"https://{domain}/"  # The home page can have this address.
        findings.signals.append(Signal("website", address, "failed", detail=detail))
    return findings, reader


async def research_site(
    reader: SiteReader,
    findings: Findings,
    name: str,
    domain: str,
    headlines: asyncio.Task,
    filing: asyncio.Task,
) -> None:
    home = await reader.read_home(domain)
    if home.status == "ok":
        findings.needs_plan = True
        await asyncio.gather(reader.add_sitemap(home.url), reader.add_stories(home.url))
        findings.identity, pages, guesses = await research.plan_first(name, home, reader.links)
        findings.needs_plan = False
        await asyncio.gather(
            reader.read_all(pages + guesses), read_annual_report(reader, home.url, filing)
        )
        reader.forget_missing(guesses)
    known = findings.identity or f"the company whose website is {domain}"
    links = reader.links if home.status == "ok" else {}
    found = [signal for signal in await headlines if signal.status == "ok"]
    pages, news = await research.plan_deeper(name, known, reader.signals, links, found)
    # Code adds the pages about data deals that the AI passed over, so they never depend on its choice.
    proof = research.pages_about_deals(links, home.url)
    await reader.read_all(pages + proof + [("news", item.url) for item in news])
    add_headlines(reader.signals, news)


async def read_annual_report(reader: SiteReader, home: str, filing: asyncio.Task) -> None:
    """A company that is not on a US stock exchange can have a report on its own website."""
    if not any(signal.status == "ok" for signal in await filing):
        await reader.read_annual_report(home)


def refuse_other_companies(signals: list[Signal], name: str, domain: str) -> None:
    """Many sites link to a policy of Google or another partner. It says nothing about this company.

    A page on another website counts only if it names the company, as a hosted trust center does.
    """
    home = next((s.url for s in signals if s.kind == "website"), f"https://{domain}/")
    for signal in signals:
        ours = same_site(home, signal.url) or same_site(f"https://{domain}/", signal.url)
        if signal.kind == "news" or signal.status != "ok" or ours:
            continue
        if not any(mentions(word, signal.text) for word in (name, domain.split(".")[0])):
            signal.status, signal.text = "empty", ""
            signal.detail = "a page of another company that does not name this one"


def add_headlines(signals: list[Signal], news: list[Signal]) -> None:
    """Gives each opened article its date and headline. If it did not open, keeps the headline."""
    opened = {signal.url: signal for signal in signals if signal.kind == "news"}
    for item in news:
        article = opened.get(item.url)
        if article is None:
            continue  # It redirected to another address; the article text is still saved.
        article.published_at, article.source = item.published_at, item.source
        if article.status == "ok":
            article.text = f"{item.text}\n{article.text}"[:8_000]
        else:
            article.detail = f"headline only: {article.detail}"
            article.status, article.text = "ok", item.text


async def within(seconds: float, work: Coroutine, silent: str) -> list[Signal]:
    try:
        return await asyncio.wait_for(work, seconds)
    except Exception:  # noqa: BLE001 - this source failed, the others go on.
        kind, detail = silent.split(": ")
        return [Signal(kind, "", "failed", detail=detail)]
