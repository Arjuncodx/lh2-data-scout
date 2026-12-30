"""Opens web pages in a real browser and returns only the text that a person can see."""

import asyncio
import contextlib
import html
import io
import re
import time
from datetime import UTC
from typing import Self
from urllib.parse import urldefrag, urlsplit

import httpx
from playwright.async_api import Browser, BrowserContext
from playwright.async_api import Error as BrowserError
from protego import Protego
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.evidence import Signal, clean_text
from app.filings import useful_passages
from app.safety import UNREACHABLE

BOT_NAME = "CompanyResearchBot"
PAGE_SECONDS = 30
PAGES_AT_ONCE = 3
LITTLE_TEXT = 300
SHORT_PAGE = 4_000
MAX_PDF_PAGES = 60
# An annual report has hundreds of pages. We look through them for a while and keep what matters.
MAX_REPORT_PAGES = 500
REPORT_SECONDS = 30
MAX_REPORT_BYTES = 40_000_000
MAX_SITEMAPS = 4
MAX_SITEMAP_LINKS = 3_000
MAX_FEEDS = 2
MAX_STORIES = 25
# Most posts are marketing, so only headlines that can say something about a deal are offered.
DEAL = re.compile(
    r"licen[sc]|\bdata\b|dataset|partner|collaborat|agreement|acqui|merge|layoff|shut|bankrupt"
    r"|restructur|\bsells?\b|\bsold\b|funding|raises|series [a-e]\b",
    re.IGNORECASE,
)

ROBOTS = "robots.txt asks bots not to read this page"
NO_ANSWER = "the site did not answer"
BLOCKED_TITLE = re.compile(
    r"just a moment|attention required|access denied|are you (a )?(human|robot)|captcha"
    r"|security check|verify you are|bot verification|pardon our interruption",
    re.IGNORECASE,
)

NO_SCRIPTS = re.compile(r"java ?script|no-?js|noscript", re.IGNORECASE)

TRACKING = re.compile(r"utm_|gclid|fbclid|msclkid|_ga|_hs|mc_", re.IGNORECASE)

# Opens the sections that a visitor can open with a click, hides text that nobody can see, then
# returns what is left with the links on the page.
READ_PAGE = """() => {
  document.querySelectorAll('details').forEach((section) => { section.open = true; });
  for (const button of document.querySelectorAll('[aria-expanded=false][aria-controls]')) {
    const section = document.getElementById(button.getAttribute('aria-controls'));
    if (!section || button.closest('nav, header')) continue;
    section.hidden = false;
    if (getComputedStyle(section).display === 'none') section.style.display = 'block';
  }
  const clear = (color) => color === 'transparent' || /^rgba\\(.*, 0\\)$/.test(color);
  const behind = (element) => {
    for (let e = element; e; e = e.parentElement) {
      const style = getComputedStyle(e);
      if (style.backgroundImage !== 'none') return null;
      if (!clear(style.backgroundColor)) return style.backgroundColor;
    }
    return 'rgb(255, 255, 255)';
  };
  const gradient = (e) => [e, e.parentElement].some(
    (x) => x && getComputedStyle(x).webkitBackgroundClip === 'text');
  const unseen = [];
  for (const element of document.body.querySelectorAll('*')) {
    if (![...element.childNodes].some((n) => n.nodeType === 3 && n.data.trim())) continue;
    const style = getComputedStyle(element);
    const box = element.getBoundingClientRect();
    if (!element.checkVisibility({opacityProperty: true, visibilityProperty: true})
        || parseFloat(style.fontSize) < 4
        || box.width < 2 || box.height < 2
        || box.right + scrollX <= 0 || box.bottom + scrollY <= 0
        || (!gradient(element) && (clear(style.color) || style.color === behind(element)))) {
      unseen.push(element);
    }
  }
  unseen.forEach((element) => element.style.setProperty('display', 'none', 'important'));
  return {
    title: document.title,
    text: document.body.innerText,
    login: !!document.querySelector('input[type=password]'),
    links: [...document.querySelectorAll('a[href]')].map(
      (a) => [a.href, (a.textContent || '').trim().slice(0, 80)]).slice(0, 1500),
    feeds: [...document.querySelectorAll('link[rel~=alternate][href]')].filter(
      (l) => /rss|atom/i.test(l.type)).map((l) => l.href),
    embeds: [...document.querySelectorAll('script[src], iframe[src]')].map((e) => e.src),
  };
}"""


class SiteReader:
    """Opens pages for one company and remembers every link it sees.

    Each result goes into `signals` at once, so running out of time never loses a finished page.
    """

    def __init__(self, browser: Browser, client: httpx.AsyncClient, proxy_url: str):
        self._browser = browser
        # Looks like the browser it is, and still says openly that it is a bot.
        self._agent = (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{browser.version.split('.')[0]}.0.0.0 Safari/537.36 {BOT_NAME}/1.0"
        )
        self._client = client
        self._proxy = {"server": proxy_url}
        self._robots: dict[str, asyncio.Task] = {}
        self._slots = asyncio.Semaphore(PAGES_AT_ONCE)
        self._opened: set[str] = set()
        self.signals: list[Signal] = []
        self.links: dict[str, str] = {}  # address: the words on the link
        self.embeds: list[str] = []
        self.feeds: list[str] = []  # The news feeds that the site itself announces.

    async def __aenter__(self) -> Self:
        self._scripts = await self._context(scripts=True)
        self._light = await self._context(scripts=False)
        return self

    async def __aexit__(self, *_) -> None:
        for context in (self._scripts, self._light):
            with contextlib.suppress(BrowserError):
                await context.close()

    async def _context(self, scripts: bool) -> BrowserContext:
        return await self._browser.new_context(
            user_agent=self._agent,
            viewport={"width": 1024, "height": 640},
            locale="en-US",
            java_script_enabled=scripts,
            reduced_motion="reduce",
            proxy=self._proxy,
            service_workers="block",
        )

    async def read_home(self, domain: str) -> Signal:
        for url in (f"https://{domain}/", f"https://www.{domain}/", f"http://{domain}/"):
            home = await self._open(self._scripts, "website", url, screenshot=True)
            if home.status != "failed":
                break
        self._remember(home)
        return home

    async def read_all(self, pages: list[tuple[str, str]]) -> None:
        """Opens (kind, address) pages, a few at a time. An address is never opened twice."""
        new = []
        for kind, url in pages:
            if page_key(url) not in self._opened:
                self._opened.add(page_key(url))
                new.append(self._read(kind, url))
        await asyncio.gather(*new)

    async def _read(self, kind: str, url: str) -> None:
        async with self._slots:
            if kind == "filing" and not is_pdf(url):
                kind = "website"  # Only a list of reports, not a report.
            if is_pdf(url):
                signal = await self._read_pdf(kind, url)
            else:
                # Without scripts first, which costs a fraction of the processor time.
                signal = await self._open(self._light, kind, url)
                if signal.detail != "HTTP 404" and needs_scripts(signal):
                    signal = await self._open(self._scripts, kind, url)
        self._remember(signal)

    def forget_missing(self, guesses: list[tuple[str, str]]) -> None:
        """An address that the AI only guessed, and that gave nothing, is not a source."""
        guessed = {page_key(url) for _, url in guesses}
        self.signals = [
            signal
            for signal in self.signals
            if signal.status in ("ok", "blocked") or page_key(signal.url) not in guessed
        ]

    def _remember(self, signal: Signal) -> None:
        self._opened.add(page_key(signal.url))
        for known in self.signals:
            # The same text at a second address is not a second source.
            if page_key(signal.url) == page_key(known.url) or signal.text == known.text != "":
                return
        self.signals.append(signal)

    async def _read_pdf(self, kind: str, url: str) -> Signal:
        if problem := await self._forbidden(url):
            return problem_signal(kind, url, problem)
        try:
            if kind == "filing":
                response = await self._client.get(url, extensions={"max_bytes": MAX_REPORT_BYTES})
                response.raise_for_status()
                return await asyncio.to_thread(report_signal, url, response.content)
            response = await self._client.get(url)
            response.raise_for_status()
            text = await asyncio.to_thread(pdf_text, response.content)
        except (httpx.HTTPError, PyPdfError, ValueError, KeyError) as error:
            return Signal(kind, url, "failed", detail=f"PDF not readable ({type(error).__name__})")
        status = "ok" if text else "empty"
        return Signal(kind, url, status, text, detail="PDF", source=page_key(url))

    async def add_sitemap(self, home: str) -> None:
        """Adds the addresses the site itself lists for search engines, often its legal pages."""
        parts = urlsplit(home)
        site = f"{parts.scheme}://{parts.netloc}"
        await self._forbidden(home)
        rules = await self._robots[site]
        waiting = list(rules.sitemaps)[:MAX_SITEMAPS] if isinstance(rules, Protego) else []
        waiting = waiting or [f"{site}/sitemap.xml"]
        for number in range(MAX_SITEMAPS):
            if number >= len(waiting):
                break
            try:
                response = await self._client.get(waiting[number])
            except httpx.HTTPError:
                continue
            for url in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", response.text)[:MAX_SITEMAP_LINKS]:
                if urlsplit(url).path.endswith((".xml", ".gz")):
                    waiting.append(url)
                elif same_site(home, url):
                    self.links.setdefault(url, "")

    async def add_stories(self, home: str) -> None:
        """Adds the company's own news from its feeds. The home page rarely links to old stories."""
        feeds = [url for url in dict.fromkeys(self.feeds) if same_site(home, url)]
        for feed in feeds[:MAX_FEEDS]:
            if await self._forbidden(feed):
                continue
            try:
                response = (await self._client.get(feed)).raise_for_status()
            except httpx.HTTPError:
                continue
            stories = [
                (url, title)
                for url, title in read_feed(response.text)
                if DEAL.search(title) and same_site(home, url)
            ]
            for url, title in stories[:MAX_STORIES]:
                if not self.links.get(url):
                    self.links[url] = title[:120]

    async def _open(
        self, context: BrowserContext, kind: str, url: str, screenshot: bool = False
    ) -> Signal:
        if problem := await self._forbidden(url):
            return problem_signal(kind, url, problem)
        page = await context.new_page()
        skipped = {"media", "font"} | (set() if screenshot else {"image"})

        async def filter_files(route):
            wanted = route.request.resource_type not in skipped
            await (route.continue_() if wanted else route.abort())

        try:
            async with asyncio.timeout(PAGE_SECONDS):
                await page.route("**/*", filter_files)
                response = await page.goto(url, wait_until="domcontentloaded")
                with contextlib.suppress(BrowserError):
                    await page.wait_for_load_state("networkidle", timeout=4_000)
                # Scrolling once makes pages show the parts that fade in.
                await page.evaluate("scrollTo(0, document.body.scrollHeight / 2)")
                await page.evaluate("scrollTo(0, 0)")
                image = None
                if screenshot:
                    image = await page.screenshot(type="jpeg", quality=50)
                content = await page.evaluate(READ_PAGE)
                final_url = urldefrag(page.url).url
        except (BrowserError, TimeoutError) as error:
            return Signal(kind, url, "failed", detail=describe(error))
        finally:
            with contextlib.suppress(BrowserError):
                await page.close()
        for link, words in content["links"]:
            if words or link not in self.links:
                self.links[urldefrag(link).url] = words
        self.embeds += content["embeds"]
        self.feeds += content["feeds"]
        status = response.status if response else 0
        if response and response.status_text == UNREACHABLE:
            return Signal(kind, url, "failed", detail=NO_ANSWER)
        text = clean_text(content["text"])
        result, detail = judge_page(status, content["title"], text, content["login"])
        if result != "ok":
            text = ""
        return Signal(
            kind, final_url, result, text, detail, source=page_key(final_url), screenshot=image
        )

    async def _forbidden(self, url: str) -> str:
        """Why we may not open this address, or nothing if we may."""
        parts = urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        if site not in self._robots:
            self._robots[site] = asyncio.create_task(self._read_robots(site))
        rules = await self._robots[site]
        if isinstance(rules, str):
            return rules
        return "" if rules is None or rules.can_fetch(url, BOT_NAME) else ROBOTS

    async def _read_robots(self, site: str) -> Protego | str | None:
        """The rules, nothing if there are none, or a problem. The standard (RFC 9309) says: no
        file means everything is allowed, but a server in trouble means nothing is allowed."""
        try:
            response = await self._client.get(f"{site}/robots.txt", timeout=12)
        except httpx.HTTPError:
            return NO_ANSWER
        if response.reason_phrase == UNREACHABLE:
            return NO_ANSWER
        if response.status_code >= 500:
            return f"robots.txt is broken (HTTP {response.status_code}), so we stay away"
        if response.status_code != 200 or "<html" in response.text[:500].lower():
            return None
        return Protego.parse(response.text[:500_000])


def read_feed(feed: str) -> list[tuple[str, str]]:
    """The address and headline of every story in an RSS or Atom feed."""
    stories = []
    for story in re.findall(r"<(?:item|entry)\b.*?</(?:item|entry)>", feed, re.DOTALL):
        title = re.search(r"<title[^>]*>(.*?)</title>", story, re.DOTALL)
        link = re.search(r"<link>(.*?)</link>", story, re.DOTALL)
        # An Atom story can have several links. The one without "rel" is the story itself.
        link = link or re.search(r"<link(?![^>]*rel=\"(?!alternate))[^>]*href=\"([^\"]+)\"", story)
        if title and link:
            words = re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", "", title[1])
            address = re.sub(r"<!\[CDATA\[|\]\]>", "", link[1])
            stories.append((html.unescape(address).strip(), clean_text(html.unescape(words))))
    return stories


def needs_scripts(signal: Signal) -> bool:
    """True if the page did not open, or if it is only a note such as "please enable JavaScript"."""
    if signal.status == "ok":
        return len(signal.text) < SHORT_PAGE and bool(NO_SCRIPTS.search(signal.text + signal.url))
    return signal.status in ("empty", "failed")


def problem_signal(kind: str, url: str, problem: str) -> Signal:
    return Signal(kind, url, "blocked" if problem == ROBOTS else "failed", detail=problem)


def judge_page(status: int, title: str, text: str, has_login: bool) -> tuple[str, str]:
    """Decides if a page is usable, and says why if it is not."""
    little = len(text) < LITTLE_TEXT
    if status in (401, 403, 429) or (little and BLOCKED_TITLE.search(f"{title} {text}")):
        return "blocked", f"the site refused our visit (HTTP {status})"
    if status >= 400 or status == 0:
        return "failed", f"HTTP {status}"
    if little and has_login:
        return "blocked", "the page needs a login"
    if len(text) < 80:
        return "empty", "the page has almost no text"
    return "ok", ""


def pdf_text(content: bytes) -> str:
    pages = PdfReader(io.BytesIO(content)).pages[:MAX_PDF_PAGES]
    return clean_text("\n".join(page.extract_text() for page in pages))


def report_signal(url: str, content: bytes) -> Signal:
    """The passages about data in an annual report, with its date, so that an old one counts less."""
    reader = PdfReader(io.BytesIO(content))
    stop = time.monotonic() + REPORT_SECONDS
    pages, read = [], 0
    for page in reader.pages[:MAX_REPORT_PAGES]:
        if time.monotonic() > stop:
            break
        pages.append(clean_text(page.extract_text(), limit=None))
        read += 1
    text = useful_passages(pages)
    signal = Signal("filing", url, "ok" if text else "empty", text, source=page_key(url))
    signal.detail = f"annual report from the company's website, {read} of {len(reader.pages)} pages"
    with contextlib.suppress(PyPdfError, ValueError, AttributeError):
        created = reader.metadata.creation_date
        signal.published_at = created if created.tzinfo else created.replace(tzinfo=UTC)
    return signal


def is_pdf(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(".pdf")


def same_site(home: str, url: str) -> bool:
    ours = (urlsplit(home).hostname or "").removeprefix("www.")
    theirs = urlsplit(url).hostname or ""
    return theirs == ours or theirs.endswith(f".{ours}")


def page_key(url: str) -> str:
    """The same for two addresses of one page. "?id=12" and "?id=13" are different documents."""
    parts = urlsplit(url)
    query = "&".join(sorted(p for p in parts.query.split("&") if p and not TRACKING.match(p)))
    host = (parts.hostname or "").removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}{'?' if query else ''}{query}".lower()


def describe(error: Exception) -> str:
    if isinstance(error, TimeoutError) or "Timeout" in type(error).__name__:
        return "the page took too long"
    found = re.search(r"net::(ERR_\w+)", str(error))
    return f"the page did not open ({found[1] if found else type(error).__name__})"
