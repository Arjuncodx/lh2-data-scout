"""Proof that a company shared data before. Every answer of a website or an AI is saved here."""

import httpx
import pytest

from app import badges, collect, lh2, research, sharing
from app.evidence import Signal
from app.score import EXPLORE, PASS, Fact, allowed_verdicts, weigh_best_asset
from tests.test_judge import TODAY, check, found, lh2_match
from tests.test_research import web

SELLS = "Customers receive our de-identified clinical records under an annual data licence"
RESELLS = "We are a reseller of data from third-party providers across forty countries"
API = "The Professional plan of our API costs 99 dollars a month for each seat"
STUDY = "This cohort study used claims data from Acme Health to compare two treatments"
OPEN = "Everybody can download it. Ten thousand labelled recordings of short sentences"


def page(kind, text):
    return Signal(kind, f"https://acme.test/{kind}", "ok", f"{text}. More text.", id=1)


def paper(summary, authors=""):
    return {
        "source": "MED",
        "id": "1",
        "title": "A study",
        "abstractText": f"<h4>Methods</h4>{summary}.",
        "affiliation": authors,
    }


def library(*papers):
    return web({"europepmc": {"resultList": {"result": list(papers)}}})


async def test_a_paper_that_names_data_of_the_company_is_kept():
    (signal,) = await sharing.find_papers(library(paper(STUDY)), "Acme Health", "acme.com")
    assert (signal.kind, signal.status) == ("papers", "ok") and STUDY in signal.text
    assert signal.url == "https://europepmc.org/article/MED/1"


@pytest.mark.parametrize(
    ("name", "domain", "summary"),
    [
        ("Proton", "proton.me", "We analysed Proton data from the beam of a cyclotron"),
        ("Acme Health", "acme.com", "Claims data from Acme Dental were used"),
        ("Acme Health", "acme.com", "Two authors received fees from Acme Health"),
        ("Motive", "gomotive.com", "Motive data were scored by two psychologists"),
    ],
)
async def test_the_same_name_but_another_company_is_not_used(name, domain, summary):
    (signal,) = await sharing.find_papers(library(paper(summary)), name, domain)
    assert (signal.status, signal.text) == ("empty", "")


def dataset(name, licence="cc0-1.0", **more):
    card = {"license": licence} if licence else {}
    return {"id": f"acme/{name}", "cardData": card, "description": "Recordings."} | more


async def test_only_an_account_that_the_companys_own_website_links_to_counts():
    client = web({"huggingface.co/api": [dataset("voices")]})
    for links in ([], ["https://huggingface.co/google"], ["https://huggingface.co/docs/hub"]):
        (signal,) = await sharing.find_datasets(client, "Acme", "acme.com", links)
        assert signal.status == "empty"
    links = ["https://huggingface.co/acme"]
    (signal,) = await sharing.find_datasets(client, "Acme", "acme.com", links)
    assert signal.status == "ok" and "Everybody can download it" in signal.text


async def test_a_dataset_that_needs_a_request_or_has_no_licence_is_not_free():
    closed = [dataset("a", gated="manual"), dataset("b", licence=None), dataset("c", private=True)]
    client = web({"huggingface.co/api": closed})
    links = ["https://huggingface.co/acme"]
    (signal,) = await sharing.find_datasets(client, "Acme", "acme.com", links)
    assert signal.status == "empty"


async def test_a_silent_source_is_reported_and_stops_nobody():
    def refuse(request):
        return httpx.Response(503)

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    work = sharing.find_papers(client, "Acme Health", "acme.com")
    (signal,) = await collect.within(5, work, collect.NO_PAPERS)
    assert (signal.kind, signal.status) == ("papers", "failed")
    assert signal.detail == "the library of papers did not answer"


def rights(quote, rule="licenses_data_now", kind="website", **more):
    return check(found(quote, "rights", rights_rule=rule, **more), documents=(page(kind, quote),))


def test_a_reseller_and_a_paid_api_do_not_prove_a_licence():
    assert [reason for _, reason in rights(RESELLS).dropped] == [
        "it passes on data of others, which proves no right of its own"
    ]
    assert "does not say that customers get the data" in rights(API).dropped[0][1]
    (fact,) = rights(SELLS).facts
    assert (fact.strength, fact.rule) == ("strong", "licenses_data_now")


def test_a_paper_is_only_a_weak_hint():
    (fact,) = rights(STUDY, kind="papers").facts  # The AI called it a licence.
    assert (fact.strength, fact.rule) == ("weak", "shared_for_research")
    _, weighed = weigh_best_asset([fact], TODAY)
    assert weighed["rights"].supports == 0


def test_a_free_dataset_only_counts_against_scarcity():
    document = page("datasets", OPEN)
    against = found(OPEN, "scarcity", direction="against")
    checked = check(against, found(OPEN, "rights"), found(OPEN, "data"), documents=(document,))
    (fact,) = checked.facts
    assert (fact.question, fact.direction, fact.strength) == ("scarcity", "against", "moderate")
    assert len(checked.dropped) == 2


def test_one_free_dataset_does_not_end_a_deal():
    facts = [
        Fact(1, "data", "for", "strong", "", "", "website", "", "a", asset="own_operations"),
        Fact(2, "scarcity", "against", "moderate", "", "", "datasets", "", "b", asset="own_operations"),
    ]  # fmt: skip
    _, weighed = weigh_best_asset(facts, TODAY)
    allowed = allowed_verdicts(facts, weighed, set())
    assert EXPLORE in allowed and PASS not in allowed


def fact(number, rule, asset="own_operations", kind="website"):
    return Fact(number, "rights", "for", "strong", f"quote {number}", "", kind, "https://a.test/x",
                "a", asset=asset, rule=rule)  # fmt: skip


@pytest.mark.parametrize(
    ("facts", "struck", "expected"),
    [
        ([fact(1, "licenses_data_now")], {}, badges.LICENSES),
        ([fact(1, "licenses_data_now", kind="filing")], {}, badges.LICENSES),
        ([fact(1, "licenses_data_now", asset="whole_company")], {}, None),
        ([fact(1, "licenses_data_now", kind="news")], {}, None),
        ([fact(1, "licenses_data_now")], {1: "the second AI refused it"}, None),
        ([fact(1, "may_license_records")], {}, None),
        ([fact(1, "shared_for_research", kind="papers")], {}, badges.SHARED),
        ([fact(1, "shared_for_research"), fact(2, "licenses_data_now")], {}, badges.LICENSES),
        ([], {}, None),
    ],
)
def test_code_sets_the_badge(facts, struck, expected):
    badge = badges.find(facts, "its own data", struck)
    assert (badge and badge["name"]) == expected


def test_a_licence_for_other_data_gives_no_badge():
    facts = [fact(1, "licenses_data_now"), fact(2, "customers_own_it", asset="customer_content")]
    assert badges.find(facts, "customers' data", {}) is None
    assert badges.find(facts, "its own data", {})["quote"] == "quote 1"


def test_data_that_is_already_sold_fails_the_test_of_lh2():
    given = lh2.Match.model_validate(lh2_match("yes", [1], "medical"))
    match = lh2.check(given, {1: "1.2 million consultations"})
    lh2.already_sold(match, 1)
    assert match["criteria"]["unsold"] == {"answer": "no", "facts": [1]}
    assert match["priority"] == lh2.priority({k: v["answer"] for k, v in match["criteria"].items()})


def test_pages_about_data_deals_are_read_even_if_the_ai_passes_over_them():
    links = {
        "https://acme.com/legal/dpa/2023/old": "Data processing agreement",
        "https://acme.com/legal/dpa": "DPA",
        "https://acme.com/data-licensing": "",
        "https://acme.com/pricing": "Pricing",
        "https://other.com/data-licensing": "Data licensing",
        "https://acme.com/blog/updates": "Update page",
    }
    assert research.pages_about_deals(links, "https://acme.com/") == [
        ("terms", "https://acme.com/legal/dpa"),
        ("website", "https://acme.com/data-licensing"),
        ("website", "https://acme.com/pricing"),
    ]
