"""The laws and the points are fixed rules, so every one of them can be tested without an AI."""

import pytest

from app import metrics, passages, rules
from app.passages import Source


def places(company=None, people=(), kinds=()):
    def item(value):
        return {"value": value, "quote": f"quote about {value}", "url": "https://a.com"}

    return {
        "company": item(company) if company else None,
        "people": [item(place) for place in people],
        "kinds": [item(kind) for kind in kinds],
    }


def effects(where, buyer):
    return {rule.key: rule.effect for rule in rules.check(where, buyer)}


def test_american_health_data_depends_on_where_it_goes():
    hospital = places("US", ["US"], ["health"])
    assert effects(hospital, "US") == {"hipaa": "contract", "california": "contract"}
    india = effects(hospital, "IN")
    assert india["bulk"] == "contract" and india["dpdp"] == "check"
    assert effects(hospital, "CN")["bulk"] == "stop"
    first = rules.check(hospital, "CN")[0]
    assert first.key == "bulk" and "forbidden" in first.meaning
    assert first.because == ["quote about US", "quote about US", "quote about health"]


def test_european_data_may_go_to_some_countries_more_easily():
    german = places("DE", ["EU"], ["financial"])
    assert "standard contractual clauses" in rules.check(german, "IN")[0].ask
    assert "Data Privacy Framework" in rules.check(german, "US")[0].meaning
    assert "stays inside the EU" in rules.check(german, "EU")[0].meaning


def test_indian_law_reaches_sellers_and_buyers_in_india():
    assert "agree to a clear purpose" in rules.check(places("IN"), "US")[0].meaning
    assert "live outside India" in rules.check(places("US"), "IN")[-1].meaning
    assert effects(places("US"), "US") == {}


def test_a_country_that_is_not_on_the_list_is_said_openly():
    (rule,) = rules.check(places("BR"), "US")
    assert rule.key == "local" and "does not cover" in rule.meaning


@pytest.mark.parametrize(
    ("question", "buyer"),
    [
        ("Can data go from the USA to India?", "IN"),
        ("Can we use it in Europe?", "EU"),
        ("Which laws matter?", "GB"),
        ("Compare India and China", "GB"),
    ],
)
def test_the_buyer_is_the_other_country_in_the_question(question, buyer):
    assert rules.buyer_in(question, places("US"), "GB") == buyer


async def test_a_place_without_a_real_quote_is_dropped(saved_ai):
    text = "Acme is headquartered in Pune, India. We hold patient records of two million people."
    saved_ai.answers["Found"] = {
        "company": {"country": "in", "source": 0, "quote": "Acme is headquartered in Pune, India"},
        "people": [
            {"country": "US", "source": 0, "quote": "our patients live in the United States"}
        ],
        "kinds": [{"kind": "health", "source": 99, "quote": "We hold patient records"}],
    }
    pages = [{"kind": "website", "url": "https://a.com", "text": text}]
    found = await rules.find_places("Acme", [], pages)
    assert found["company"]["value"] == "IN" and found["people"] == found["kinds"] == []


async def test_data_that_a_company_refuses_is_not_data_that_it_has(saved_ai):
    quote = "personal data concerning health"
    text = f"You will not send us {quote} of anyone. We store payment records of our users."
    saved_ai.answers["Found"] = {
        "company": None,
        "people": [],
        "kinds": [
            {"kind": "health", "source": 0, "quote": quote},
            {"kind": "financial", "source": 0, "quote": "We store payment records of our users"},
        ],
    }
    pages = [{"kind": "website", "url": "https://a.com", "text": text}]
    found = await rules.find_places("Acme", [], pages)
    assert [kind["value"] for kind in found["kinds"]] == ["financial"]


def test_a_definition_in_a_contract_is_not_data_that_a_company_has():
    definition = "“Sensitive Data” means (a) genetic data, data concerning health, (b) trade union"
    lists = "Categories include name, location and email address"
    holds = "We store the GPS location of 40,000 trucks and the medical history of drivers"
    text = f"{definition}. {lists}. {holds}."
    url = "https://a.com"

    def saved(*kinds):
        found = [{"value": value, "quote": quote, "url": url} for value, quote in kinds]
        return {"company": None, "people": [], "kinds": found}

    def kept(places, facts=()):
        pages = [{"url": url, "text": text}]
        return [k["value"] for k in rules.only_held(places, facts, pages)["kinds"]]

    legal = saved(("health", "data concerning health"), ("location", "name, location and email"))
    assert kept(legal) == []
    real = saved(("health", "medical history of drivers"), ("location", "GPS location of 40,000"))
    assert kept(real) == ["health", "location"]
    fact = {"question": "data", "direction": "for", "url": url, "struck": ""}
    paid = fact | {"quote": "“Transaction Data” refers to data in relation to transactions"}
    assert kept(legal, [paid]) == ["financial"]
    assert kept(legal, [paid | {"struck": "wrong"}, paid | {"direction": "against"}]) == []


def proof(direction, strength):
    return {"direction": direction, "strength": strength}


@pytest.mark.parametrize(
    ("found", "score", "mark"),
    [
        ([], None, "none"),
        ([proof("for", "weak"), proof("for", "strong")], 10, "for"),
        ([proof("for", "moderate")], 6, "for"),
        ([proof("for", "weak")], 3, "for"),
        ([proof("against", "weak")], 0, "against"),
        ([proof("for", "strong"), proof("against", "strong")], None, "open"),
    ],
)
def test_points_follow_fixed_rules(found, score, mark):
    result = metrics.give_points(found)
    assert (result["score"], result["mark"]) == (score, mark)


async def test_a_job_post_never_proves_a_metric_alone(saved_ai):
    quote = "you will grow our data partnerships"
    saved_ai.answers["Search"] = {
        "proof": [
            {"source": 0, "quote": quote, "direction": "for", "strength": "strong", "says": "Yes."}
        ]
    }
    sources = [Source("jobs", "https://a.com/job", f"In this role {quote} in Europe.")]
    result = await metrics.measure("Acme", "Data partnership", "", sources)
    assert result["score"] == 6 and result["proof"][0]["quote"] == quote


def test_common_words_do_not_find_a_paragraph():
    pages = [
        {"kind": "website", "url": "https://a.com", "text": "This is what we do for you. " * 9}
    ]
    assert passages.best_passages("What is this for?", pages) == []
