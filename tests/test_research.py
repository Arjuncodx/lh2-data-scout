from datetime import date

import httpx
import pytest

from app import collect, feeds, filings, llm, lookup, research
from app.evidence import Signal

HOME = Signal("website", "https://acme.com/", "ok", "Acme records things.")
LINKS = {
    "https://acme.com/blog/one": "One",
    "https://acme.com/legal/dpa": "Data processing",
    "https://acme.com/privacy": "Privacy",
    "mailto:a@acme.com": "Mail",
    "https://acme.com/about": "About",
}


async def test_the_ai_chooses_pages_by_number_and_wrong_numbers_are_ignored(saved_ai):
    order = research.pick_links(LINKS, set())
    saved_ai.answers["FirstPlan"] = {
        "identity": "Acme records things.",
        "pages": [{"link": 0, "kind": "terms"}, {"link": 999, "kind": "website"}],
        "unlinked": [
            {"url": "https://data.acme.com/licensing", "kind": "website"},
            {"url": "https://evil.test/x", "kind": "website"},
        ],
    }
    identity, pages, guesses = await research.plan_first("Acme", HOME, LINKS)
    assert identity and pages == [("terms", order[0][0])]
    assert guesses == [("website", "https://data.acme.com/licensing")]  # Only its own site.


async def test_without_an_ai_the_company_waits(saved_ai):
    with pytest.raises(llm.LLMUnavailable):
        await research.plan_first("Acme", HOME, LINKS)


def test_legal_pages_come_first_and_read_pages_are_left_out():
    links = [url for url, _ in research.pick_links(LINKS, {"acme.com/privacy"})]
    assert links == [
        "https://acme.com/legal/dpa",
        "https://acme.com/about",
        "https://acme.com/blog/one",
    ]


async def test_news_about_another_company_is_left_out(saved_ai):
    news = [
        feeds.news_signal(f"https://n.com/{n}", f"Acme {n}", "", feeds.datetime.now(feeds.UTC))
        for n in range(3)
    ]
    saved_ai.answers["DeeperPlan"] = {"pages": [], "news": [2, 2, 40]}
    assert await research.plan_deeper("Acme", "", [HOME], {}, news) == ([], [news[2]])


def web(answers):
    """A client whose answers are saved here, so no test uses the internet."""

    def reply(request):
        for part, answer in answers.items():
            if part in str(request.url):
                return httpx.Response(
                    200, **({"text": answer} if isinstance(answer, str) else {"json": answer})
                )
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(reply), follow_redirects=True)


BOARD = {
    "jobs": [
        {
            "id": 1,
            "title": "Data Partnerships Lead",
            "absolute_url": "https://b/1",
            "company_name": "Other Firm",
        }
    ]
}
JOB = {"id": 1, "content": "&lt;p&gt;License &lt;b&gt;data&lt;/b&gt;&lt;/p&gt;"}


async def test_a_guessed_job_board_must_carry_the_company_name():
    client = web({"/jobs/1": JOB, "boards/acme/jobs": BOARD})
    assert (await feeds.read_jobs(client, "Acme", "acme.com", []))[0].status == "empty"
    (job,) = await feeds.read_jobs(client, "Other Firm", "acme.com", [])
    assert (job.status, job.source, "License data" in job.text) == ("ok", "greenhouse:acme", True)


async def test_a_linked_job_board_is_trusted():
    client = web({"/jobs/1": JOB, "boards/acmehq/jobs": BOARD})
    links = ["https://boards.greenhouse.io/acmehq"]
    assert (await feeds.read_jobs(client, "Acme", "acme.com", links))[0].status == "ok"


USEFUL = "We license our proprietary data to customers under multi-year agreements. " * 3
EXCLUSIVE = "The seller will not license these records to any other party for eighteen months. " * 2
SMALL_TALK = "The weather was mild this year. " * 9
TODAY = date(2026, 12, 30)


def sec(filed, **pages):
    """The answers of the SEC for one company. Each filing is (form, day, items)."""
    listed = {
        "form": [form for form, _, _ in filed],
        "accessionNumber": [f"{n}-{n}" for n in range(len(filed))],
        "primaryDocument": [f"{n}.htm" for n in range(len(filed))],
        "filingDate": [day for _, day, _ in filed],
        "items": [items for _, _, items in filed],
    }
    return web(
        {
            "company_tickers": {"0": {"cik_str": 5, "title": "Acme Inc."}},
            "CIK0000000005": {"filings": {"recent": listed}},
            **{f"/{name[1:]}.htm": page for name, page in pages.items()},
        }
    )


async def test_only_useful_paragraphs_of_an_annual_report_are_kept():
    client = sec([("10-K", "2026-02-01", "")], _0=f"<p>{USEFUL}</p><p>{SMALL_TALK}</p>")
    (report,) = await filings.read_filings(client, "Acme", TODAY)
    assert report.text == USEFUL.strip() and "10-K" in report.detail
    assert await filings.read_filings(client, "Acme Rockets", TODAY) == []


async def test_a_recent_data_deal_is_read_whole_because_the_limits_follow_the_deal():
    client = sec(
        [("8-K", "2026-10-23", "8.01"), ("10-K", "2026-02-01", "")],
        _0=f"<p>{USEFUL}</p><p>{EXCLUSIVE}</p>",
        _1=f"<p>{USEFUL}</p>",
    )
    report, deal = await filings.read_filings(client, "Acme", TODAY)
    assert "10-K" in report.detail and deal.detail == "8-K filed 2026-10-23"
    assert EXCLUSIVE.strip() in deal.text and f"{deal.published_at:%Y-%m-%d}" == "2026-10-23"
    # Both come from the same company, so they do not confirm each other.
    assert report.source == deal.source


async def test_events_that_say_nothing_about_data_are_left_out():
    client = sec(
        [
            ("8-K", "2026-10-23", "8.01"),  # Nothing about data.
            ("8-K", "2026-10-22", "2.02"),  # Quarterly results.
            ("8-K", "2024-10-22", "8.01"),  # Too old.
        ],
        _0=f"<p>{SMALL_TALK}</p>",
        _1=f"<p>{USEFUL}</p>",
        _2=f"<p>{USEFUL}</p>",
    )
    assert await filings.read_filings(client, "Acme", TODAY) == []


async def test_a_bankruptcy_is_kept_even_if_it_does_not_mention_data():
    client = sec([("8-K", "2026-10-23", "1.03,9.01")], _0=f"<p>{SMALL_TALK}</p>")
    (event,) = await filings.read_filings(client, "Acme", TODAY)
    assert event.status == "ok"


async def test_an_event_that_does_not_open_never_loses_the_annual_report():
    client = sec([("8-K", "2026-10-23", "1.01"), ("10-K", "2026-02-01", "")], _1=f"<p>{USEFUL}</p>")
    report, event = await filings.read_filings(client, "Acme", TODAY)
    assert (report.status, event.status) == ("ok", "failed")


def test_a_passage_of_a_pdf_keeps_its_neighbours_and_marks_the_gaps():
    page = (
        "One.\nWe own the\ntest data. We license our data to hospitals. Not the names. Two. Three."
    )
    assert filings.useful_passages([page, SMALL_TALK]) == (
        "We own the test data. We license our data to hospitals. Not the names."
    )
    far = "Our data grows. A. B. C. D. The dataset is large."
    assert filings.useful_passages([far]) == "Our data grows. A.\nD. The dataset is large."


ACME = "https://acme.in/investors/"


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        ({"Annual%20Report%202024-25.pdf": "", "Annual%20Report%202025-26.pdf": ""}, 1),
        ({"annual-report/ar-26.pdf": "Annual Report", "annual-report/ar-25.pdf": ""}, 0),
        ({"a.pdf": "Integrated Report 2026", "b.pdf": "Subsidiary Annual Report 2026"}, 0),
        ({"annual-report-2025.pdf": "", "annual_reports/2026/agm.pdf": "AGM transcript"}, 0),
        ({"annual-report.html": "Annual Report 2026", "results.pdf": "Results 2026"}, None),
    ],
)
def test_the_newest_annual_report_is_found(links, expected):
    found = research.newest_report({ACME + path: words for path, words in links.items()})
    assert found == (None if expected is None else ACME + list(links)[expected])


def test_the_stock_exchanges_are_left_alone_because_their_terms_forbid_robots():
    links = {
        "https://nsearchives.nseindia.com/annual_reports/AR_2026.pdf": "Annual Report 2026",
        "https://www.bseindia.com/annual-report-2026.pdf": "Annual Report 2026",
    }
    assert research.newest_report(links) is None and research.pick_links(links, set()) == []


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("<title>Acme | Recording</title>", "acme.com"),
        ("<title>Welcome</title>", None),
        ("<title>Acme.com</title> This domain is for sale", None),
    ],
)
async def test_a_website_counts_only_if_it_carries_the_name(page, expected):
    assert await lookup.verify(web({"acme.com": page}), "Acme", "acme.com") == expected


async def test_a_website_named_by_the_ai_is_still_checked(saved_ai, monkeypatch):
    opened = []

    async def verify(client, name, domain):
        opened.append(domain)
        return domain if domain in ("acme.org", "acme.com") else None

    async def suggested(client, name):
        return ["acme.org", "acme.com"]

    monkeypatch.setattr(lookup, "verify", verify)
    monkeypatch.setattr(lookup, "suggested", suggested)
    saved_ai.answers["Website"] = {"domain": "acme.com"}
    assert await lookup.find_website("Acme") == "acme.com"
    saved_ai.answers["Website"] = {"domain": "invented.com"}
    assert await lookup.find_website("Acme") is None  # Two real candidates, so nobody guesses.
    saved_ai.answers["Website"] = {"domain": "http://127.0.0.1/"}
    await lookup.find_website("Acme")
    assert "127.0.0.1" not in opened


def test_the_policy_of_another_company_is_not_evidence():
    def page(kind, url, text):
        return Signal(kind, url, "ok", text)

    signals = [
        page("website", "https://www.acme-health.com/", "Welcome"),
        page("terms", "https://legal.acme-health.com/t", "The customer owns the data"),
        page("privacy", "https://policies.google.com/privacy", "Google collects information"),
        page("terms", "https://trust.example.com/x", "Acme Health is certified"),
        page("news", "https://paper.example.com/x", "A merger"),
    ]
    collect.refuse_other_companies(signals, "Acme Health, Inc.", "acme-health.com")
    assert [signal.status for signal in signals] == ["ok", "ok", "empty", "ok", "ok"]
    assert "another company" in signals[2].detail and not signals[2].text


async def test_nobody_looked_is_not_the_same_as_no_news(monkeypatch):
    monkeypatch.setattr(feeds, "NEWS_PAUSE", 0)
    answers = {"hn.algolia.com": {"hits": []}, "gdeltproject": "Please ask less often"}
    (silent,) = await feeds.find_news(web(answers), "Acme")
    assert (silent.status, silent.detail) == ("empty", "GDELT did not answer")
    (silent,) = await feeds.find_news(web({}), "Acme")
    assert (silent.status, silent.detail) == ("failed", "Hacker News and GDELT did not answer")
    assert await feeds.find_news(web(answers | {"gdeltproject": {}}), "Acme") == []
