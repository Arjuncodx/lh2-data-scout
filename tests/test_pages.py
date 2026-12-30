"""These tests open a real browser on a small local website."""

import asyncio
import contextlib

import pytest
from playwright.async_api import async_playwright

from app import pages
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
    found = await collect("Gone", "gone.invalid")
    assert {signal.kind: signal.status for signal in found.signals} == {
        "website": "failed",
        "jobs": "failed",
        "news": "empty",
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

    async def slow(*_):
        await asyncio.sleep(60)

    test_site["acme.test/"] = (200, {}, f"<title>Acme</title>{LONG}")
    for source in ("app.feeds.find_news", "app.filings.read_filings", "app.feeds.read_jobs"):
        monkeypatch.setattr(source, nothing)
    monkeypatch.setattr("app.research.plan_first", slow)
    monkeypatch.setattr("app.collect.SITE_SECONDS", 5)
    found = await collect("Acme", "acme.test")
    home, note = [signal for signal in found.signals if signal.kind == "website"]
    assert home.status == "ok"
    assert (note.status, note.detail) == ("failed", "time ran out before every page was read")


def pdf(*pages, created="D:20260701000000Z"):
    """A small PDF with one line of text on each page."""
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Kids[{kids}]/Count {len(pages)}>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    for n, words in enumerate(pages):
        text = f"BT /F1 9 Tf 20 700 Td ({words}) Tj ET"
        objects += [
            (
                f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 9000 800]/Contents {5 + 2 * n} 0 R"
                "/Resources<</Font<</F1 3 0 R>>>>>>"
            ),
            f"<</Length {len(text)}>>stream\n{text}\nendstream",
        ]
    objects.append(f"<</CreationDate({created})>>")
    body, places = "%PDF-1.4\n", []
    for n, item in enumerate(objects, 1):
        places.append(len(body))
        body += f"{n} 0 obj{item}endobj\n"
    table = "".join(f"{place:010d} 00000 n \n" for place in places)
    return (
        f"{body}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer"
        f"<</Size {len(objects) + 1}/Root 1 0 R/Info {len(objects)} 0 R>>\n"
        f"startxref\n{len(body)}\n%%EOF"
    )


DEAL_TEXT = "We license our data to hospitals. The names of patients are removed."


async def test_an_annual_report_is_searched_to_its_last_page(test_site, reader):
    report = pdf(*["The weather was mild."] * 80, DEAL_TEXT)
    test_site["acme.test/ar.pdf"] = (200, {"Content-Type": "application/pdf"}, report)
    await reader.read_all([("filing", "http://acme.test/ar.pdf")])
    (signal,) = reader.signals
    assert (signal.kind, signal.status, signal.text) == ("filing", "ok", DEAL_TEXT)
    assert f"{signal.published_at:%Y-%m-%d}" == "2026-07-01" and "81 of 81" in signal.detail


async def visit_an_indian_company(test_site, monkeypatch, sec_answer):
    async def nothing(*_):
        return []

    async def sec(*_):
        return sec_answer

    async def first(*_):
        return "Acme tests blood.", [("filing", "http://acme.test/investors")], []

    async def deeper(*_):
        return [], []

    test_site["acme.test/"] = (200, {}, f"<title>Acme</title>{LONG}")
    listed = '<a href="/annual-report-2025.pdf">2025</a><a href="/annual-report-2026.pdf">2026</a>'
    test_site["acme.test/investors"] = (200, {}, f"<title>Investors</title>{LONG * 2}{listed}")
    test_site["acme.test/annual-report-2026.pdf"] = (200, {}, pdf(DEAL_TEXT))
    for source in ("app.feeds.find_news", "app.feeds.read_jobs"):
        monkeypatch.setattr(source, nothing)
    monkeypatch.setattr("app.filings.read_filings", sec)
    monkeypatch.setattr("app.research.plan_first", first)
    monkeypatch.setattr("app.research.plan_deeper", deeper)
    found = await collect("Acme", "acme.test")
    return [(s.kind, s.url) for s in found.signals if s.kind != "news"]


async def test_the_report_behind_a_list_of_reports_is_read(test_site, monkeypatch):
    assert await visit_an_indian_company(test_site, monkeypatch, []) == [
        ("website", "http://acme.test/"),
        ("website", "http://acme.test/investors"),  # A list of reports is an ordinary page.
        ("filing", "http://acme.test/annual-report-2026.pdf"),
    ]


async def test_one_report_from_two_places_is_not_two_sources(test_site, monkeypatch):
    sec = pages.Signal("filing", "https://sec.test/1", "ok", DEAL_TEXT, source="sec:1")
    found = await visit_an_indian_company(test_site, monkeypatch, [sec])
    assert [url for kind, url in found if kind == "filing"] == ["https://sec.test/1"]
