"""The names come from an AI, so every check around them is tested here with invented companies."""

import httpx
import pytest

from app import finder

SCANS = "Our clinics in Pune make 9,000 X-ray scans a day and write a report for each of them."
PAGES = {
    "acme.com": f"<h1>Acme Diagnostics</h1><p>{SCANS}</p>",
    "claims.com": "<h1>Claims Desk</h1><p>We settle insurance claims for scans.</p>",
    "bought.com": "<h1>Another firm</h1><p>This address is for sale.</p>",
}


@pytest.fixture
def sites(monkeypatch):
    def reply(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "closed.com" and path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /")
        if host == "dead.com":
            raise httpx.ConnectError("no such host")
        if path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=PAGES.get(host, "Closed Clinic"))

    def client(proxy_url):
        return httpx.AsyncClient(transport=httpx.MockTransport(reply))

    monkeypatch.setattr(finder, "safe_client", client)


async def test_only_companies_with_a_working_website_are_suggested(sites, saved_ai):
    names = {
        "Claims Desk": "claims.com",
        "Acme Diagnostics": "https://www.acme.com/about",
        "Vanished": "bought.com",
        "Dead": "dead.com",
        "Closed Clinic": "closed.com",
        "No Website": "unknown",
    }
    saved_ai.answers["Suggestions"] = {
        "companies": [{"name": n, "website": w, "why": "It makes scans."} for n, w in names.items()]
    }
    saved_ai.answers["Matches"] = {
        "matches": [
            {"company": 0, "quote": "We make scans of our own patients"},  # Not on the page.
            {"company": 1, "quote": "make 9,000 X-ray scans a day"},
            {"company": 7, "quote": "make 9,000 X-ray scans a day"},
        ]
    }
    answer = await finder.suggest("scans with reports", {"claims.com": 4})
    first, *others = answer["companies"]
    assert (first["name"], first["domain"]) == ("Acme Diagnostics", "acme.com")
    assert first["sentence"] == "make 9,000 X-ray scans a day" and "text" not in first
    assert {c["name"]: (c["checked"], c["sentence"], c["known"]) for c in others} == {
        "Claims Desk": (True, "", 4),
        "Closed Clinic": (False, "", None),  # robots.txt asks us to stay away, so nobody looked.
    }
    assert answer["left_out"] == 2  # Two websites were dead or belong to somebody else.


@pytest.mark.parametrize(
    ("name", "text", "result"),
    [
        ("Vijaya Diagnostic Centre", "Welcome to Vijaya Diagnostics", True),
        ("Dr Lal PathLabs", "Dr. Lal Path Labs, your lab", True),
        ("Big Data Co", "A big day for all", False),
    ],
)
def test_a_page_must_name_the_company(name, text, result):
    assert finder.is_named(name, text) is result
