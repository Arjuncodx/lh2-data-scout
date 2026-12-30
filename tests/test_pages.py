"""These tests open a real browser on a small local website."""

import asyncio
import contextlib

import pytest
from playwright.async_api import async_playwright

from app import llm, pages
from app.collect import collect, safe_client
from app.safety import SafeProxy

LONG = "<p>We record and store the sound of every ward round in our nine hospitals. " * 8


@pytest.fixture
async def reader(test_site):
    async with SafeProxy() as proxy, safe_client(proxy.url) as client, async_playwright() as p:
        browser = await p.chromium.launch(proxy={"server": proxy.url})
        async with pages.SiteReader(browser, client, proxy.url) as reader:
            yield reader
        with contextlib.suppress(Exception):
            await browser.close()


async def test_hidden_instructions_never_reach_the_ai(test_site, reader):
    hidden = [
        '<div style="display:none">SECRET</div>',
        '<div style="font-size:1px">SECRET</div>',
        '<div style="color:#fff">SECRET</div>',
        '<div style="opacity:0">SECRET</div>',
        '<div style="position:absolute;left:-9999px">SECRET</div>',
        "<!-- SECRET -->",
    ]
    test_site["shop.test/"] = (200, {}, f"<title>Shop</title>{LONG}{''.join(hidden)}")
    home = await reader.read_home("shop.test")
    assert home.status == "ok" and "nine hospitals" in home.text
    assert "SECRET" not in home.text
    assert home.screenshot.startswith(b"\xff\xd8")


async def test_a_page_that_needs_scripts_is_read_too(test_site, reader):
    script = f"<body><script>document.body.innerHTML = {LONG!r}</script>"
    test_site["app.test/privacy"] = (200, {}, script)
    await reader.read_all([("privacy", "http://app.test/privacy")])
    assert reader.signals[0].status == "ok"


async def test_a_note_about_scripts_is_not_the_page(test_site, reader):
    """Duolingo sends browsers without scripts to a page that asks to switch them on."""
    note = "<p>Please enable JavaScript to use this site. It is free, fun and it works well. </p>"
    script = f"<body>{note * 3}<script>document.body.innerHTML = {LONG!r}</script>"
    test_site["app.test/terms"] = (200, {}, script)
    await reader.read_all([("terms", "http://app.test/terms")])
    assert "nine hospitals" in reader.signals[0].text


async def test_robots_txt_is_respected(test_site, reader):
    test_site["shy.test/robots.txt"] = (200, {}, "User-agent: *\nDisallow: /private")
    test_site["shy.test/private"] = (200, {}, LONG)
    await reader.read_all([("terms", "http://shy.test/private")])
    assert (reader.signals[0].status, reader.signals[0].text) == ("blocked", "")


async def test_a_broken_robots_txt_means_stay_away(test_site, reader):
    test_site["ill.test/robots.txt"] = (503, {}, "")
    test_site["ill.test/"] = (200, {}, LONG)
    home = await reader.read_home("ill.test")
    assert home.status == "failed" and "stay away" in home.detail


async def test_an_address_is_opened_only_once(test_site, reader):
    test_site["shop.test/a"] = (200, {}, LONG)
    await reader.read_all([("terms", "http://shop.test/a"), ("website", "http://shop.test/a/")])
    await reader.read_all([("terms", "http://www.shop.test/a#top")])
    assert len(reader.signals) == 1


async def test_the_sitemap_adds_pages_of_the_same_site_only(test_site, reader):
    test_site["shop.test/robots.txt"] = (200, {}, "Sitemap: http://shop.test/map.xml")
    links = "<loc>http://shop.test/dpa</loc><loc>http://evil.test/x</loc>"
    test_site["shop.test/map.xml"] = (200, {}, links)
    await reader.add_sitemap("http://shop.test/")
    assert list(reader.links) == ["http://shop.test/dpa"]


RSS = """<rss><channel><title>Acme data news</title>
<item><title><![CDATA[Acme &amp; Borg sign a data licence]]></title><link>http://news.test/a</link></item>
<item><title>Ten tips for summer</title><link>http://news.test/b</link></item>
<item><title>A data deal somewhere else</title><link>http://evil.test/c</link></item></channel></rss>"""
ATOM = """<feed><entry><title type="html">Acme acquires Borg</title>
<link rel="edit" href="http://news.test/edit"/><link href="http://news.test/d?a=1&amp;b=2"/></entry></feed>"""


async def test_the_companys_own_news_is_offered_but_marketing_and_other_sites_are_not(
    test_site, reader
):
    head = '<link rel="alternate" type="application/rss+xml" href="/feed">'
    test_site["news.test/"] = (200, {}, f"<head>{head}</head><body>{LONG}</body>")
    test_site["news.test/feed"] = (200, {}, RSS)
    home = await reader.read_home("news.test")
    await reader.add_stories(home.url)
    assert reader.links == {"http://news.test/a": "Acme & Borg sign a data licence"}


def test_an_atom_feed_gives_the_story_and_not_its_edit_link():
    assert pages.read_feed(ATOM) == [("http://news.test/d?a=1&b=2", "Acme acquires Borg")]


@pytest.mark.parametrize(
    ("status", "title", "text", "login", "expected"),
    [
        (200, "Acme", "x" * 500, False, "ok"),
        (403, "", "x" * 500, False, "blocked"),
        (200, "Just a moment...", "Checking your browser", False, "blocked"),
        (200, "Sign in", "Password", True, "blocked"),
        (404, "Not found", "x" * 500, False, "failed"),
        (200, "", "", False, "empty"),
    ],
)
def test_every_kind_of_page_gets_an_honest_status(status, title, text, login, expected):
    assert pages.judge_page(status, title, text, login)[0] == expected


async def test_a_dead_website_gives_honest_signals_and_no_crash(test_site, monkeypatch):
    async def nothing(*_):
        return []

    async def broken(*_):
        raise TimeoutError

    monkeypatch.setattr("app.feeds.find_news", nothing)
    monkeypatch.setattr("app.filings.read_filings", nothing)
    monkeypatch.setattr("app.feeds.read_jobs", broken)
    monkeypatch.setattr("app.sharing.find_papers", broken)
    found = await collect("Gone", "gone.invalid")
    assert {signal.kind: signal.status for signal in found.signals} == {
        "website": "failed",
        "jobs": "failed",
        "news": "empty",
        "papers": "failed",
        "datasets": "empty",
    }


async def test_the_same_text_at_a_second_address_is_not_a_second_source(test_site, reader):
    for page in ("about", "data-licensing"):
        test_site[f"acme.test/{page}"] = (200, {}, f"<title>Acme</title>{LONG}")
    await reader.read_all(
        [("website", f"http://acme.test/{p}") for p in ("about", "data-licensing")]
    )
    assert len(reader.signals) == 1


def test_two_documents_at_one_path_are_two_pages():
    first, second = "https://www.Acme.test/legal?id=12", "https://acme.test/legal/?id=13"
    assert pages.page_key(first) != pages.page_key(second)
    assert pages.page_key(first) == pages.page_key(
        "http://acme.test/legal?utm_source=x&id=12&gclid=y#top"
    )


async def test_text_behind_a_click_is_read(test_site, reader):
    """Many contracts sit in sections that a visitor has to open first."""
    test_site["acme.test/terms"] = (
        200,
        {},
        f"""<title>Terms</title>{LONG}
        <details><summary>4. Data</summary>Customers own their data.</details>
        <button aria-expanded="false" aria-controls="p5">5. Use</button>
        <div id="p5" hidden>We never sell it.</div>
        <div id="p6" hidden>Nobody can open this.</div>""",
    )
    await reader.read_all([("terms", "http://acme.test/terms")])
    text = reader.signals[0].text
    assert "Customers own their data." in text and "We never sell it." in text
    assert "Nobody can open this." not in text


async def test_a_guessed_page_counts_only_if_it_exists(test_site, reader):
    test_site["acme.test/data-licensing"] = (200, {}, f"<title>Data</title>{LONG}")
    guesses = [("website", f"http://acme.test/{page}") for page in ("data-licensing", "nothing")]
    await reader.read_all(guesses)
    reader.forget_missing(guesses)
    assert [(s.url, s.status) for s in reader.signals] == [
        ("http://acme.test/data-licensing", "ok")
    ]


async def test_a_visit_that_ran_out_of_time_says_so(test_site, monkeypatch):
    async def nothing(*_):
        return []

    async def plan(*_):
        return "It records things.", [], []

    async def slow(*_):
        await asyncio.sleep(60)

    test_site["acme.test/"] = (200, {}, f"<title>Acme</title>{LONG}")
    for source in ("app.feeds.find_news", "app.filings.read_filings", "app.feeds.read_jobs"):
        monkeypatch.setattr(source, nothing)
    monkeypatch.setattr("app.collect.SITE_SECONDS", 5)
    monkeypatch.setattr("app.research.plan_first", slow)
    with pytest.raises(llm.LLMUnavailable):  # Only a home page: the company waits.
        await collect("Acme", "acme.test")
    monkeypatch.setattr("app.research.plan_first", plan)
    monkeypatch.setattr("app.research.plan_deeper", slow)
    found = await collect("Acme", "acme.test")
    home, note = [signal for signal in found.signals if signal.kind == "website"]
    assert home.status == "ok"
    assert (note.status, note.detail) == ("failed", "time ran out before every page was read")
    assert note.url == ""  # The database keeps one row for each address, so it needs its own.
