from datetime import date
from itertools import permutations

import pytest

from app.score import (
    EXPLORE,
    PASS,
    PURSUE,
    UNSURE,
    Fact,
    biggest_gap,
    evidence_score,
    facts_about,
    settle,
    weigh,
    weigh_best_asset,
)

TODAY = date(2026, 12, 30)


def fact(number, question, direction="for", strength="strong", kind="website", source="", **more):
    return Fact(
        number, question, direction, strength, "", "", kind, "", source or f"page {number}", **more
    )


# The example from PLAN.md.
EXAMPLE = [
    fact(1, "data", strength="strong", source="product"),
    fact(2, "data", strength="moderate", source="product"),
    fact(3, "scarcity", strength="moderate"),
    fact(4, "compliance", strength="moderate", kind="privacy"),
    fact(5, "timing", strength="weak", kind="news", day=date(2026, 12, 1)),
]


def test_the_worked_example_gives_50_percent():
    weighed = weigh(EXAMPLE, TODAY)
    assert evidence_score(EXPLORE, weighed) == pytest.approx(0.496, abs=0.001)
    assert biggest_gap(weighed) == "rights"


def test_removing_support_lowers_the_score():
    whole = evidence_score(EXPLORE, weigh(EXAMPLE, TODAY))
    for left_out in EXAMPLE:
        rest = [f for f in EXAMPLE if f is not left_out]
        assert evidence_score(EXPLORE, weigh(rest, TODAY)) < whole


def test_the_order_of_facts_does_not_matter():
    scores = {
        round(evidence_score(EXPLORE, weigh(list(p), TODAY)), 9) for p in permutations(EXAMPLE)
    }
    assert len(scores) == 1


def test_repeats_from_one_source_count_less_than_separate_sources():
    same = weigh([fact(1, "data", source="a"), fact(2, "data", source="a")], TODAY)
    separate = weigh([fact(1, "data", source="a"), fact(2, "data", source="b")], TODAY)
    assert same["data"].supports < separate["data"].supports


def test_old_timing_counts_half():
    new, old = (
        weigh([fact(1, "timing", kind="news", day=day)], TODAY)["timing"].supports
        for day in (date(2026, 6, 1), date(2025, 6, 1))
    )
    assert old == new / 2


def test_no_facts_score_zero_without_an_error():
    weighed = weigh([], TODAY)
    assert [evidence_score(v, weighed) for v in (PURSUE, EXPLORE, PASS, UNSURE)] == [0, 0, 0, 0]
    assert settle(PURSUE, [], weighed, set())[0] == UNSURE


STRONG_COMPANY = [
    fact(1, "data", kind="filing", asset="own_operations"),
    fact(2, "rights", kind="filing", asset="own_operations"),
    fact(3, "scarcity", kind="filing", asset="own_operations"),
]


def decide(facts, chosen, route=frozenset({2})):
    asset, weighed = weigh_best_asset(facts, TODAY)
    return (asset, *settle(chosen, facts_about(asset, facts), weighed, set(route)))


def test_pursue_needs_a_verified_route():
    assert decide(STRONG_COMPANY, PURSUE)[1] == PURSUE
    _, verdict, _, corrected = decide(STRONG_COMPANY, PURSUE, route=())
    assert (verdict, bool(corrected)) == (EXPLORE, True)


@pytest.mark.parametrize("kind", ["jobs", "news"])
def test_a_job_post_or_news_story_never_proves_rights(kind):
    facts = [*STRONG_COMPANY]
    facts[1] = fact(2, "rights", kind=kind, asset="own_operations")
    assert decide(facts, PURSUE)[1] == EXPLORE


def test_evidence_against_rights_blocks_pursue_and_never_raises_its_score():
    before = decide(STRONG_COMPANY, PURSUE)[2]
    against = fact(4, "rights", "against", "weak", kind="terms", asset="own_operations")
    assert decide([*STRONG_COMPANY, against], PURSUE)[2] < before
    stronger = [fact(n, "rights", "against", kind="terms", asset="own_operations") for n in (4, 5)]
    assert decide([*STRONG_COMPANY, *stronger], PURSUE)[1] != PURSUE


def test_a_court_order_against_the_data_blocks_pursue():
    order = fact(4, "compliance", "against", kind="filing")
    assert decide([*STRONG_COMPANY, order], PURSUE)[1] == EXPLORE


# Linear: customers own the valuable records, and the company owns only usage statistics.
CUSTOMERS_OWN_IT = [
    fact(1, "data", asset="customer_content"),
    fact(2, "rights", "against", kind="terms", asset="customer_content"),
    fact(3, "rights", "for", kind="terms", asset="service_telemetry"),
    fact(4, "data", strength="moderate", kind="terms", asset="service_telemetry"),
]


def test_owning_usage_statistics_does_not_cancel_that_customers_own_the_records():
    asset, verdict, score, corrected = decide(CUSTOMERS_OWN_IT, PASS)
    assert (asset, verdict, corrected) == ("customers' data", PASS, "")
    assert score > 0.8
    assert decide(CUSTOMERS_OWN_IT, PURSUE, route={3})[1] == PASS


def test_customers_owning_their_records_does_not_block_the_companys_own_data():
    facts = [
        *CUSTOMERS_OWN_IT,
        fact(5, "data", asset="own_operations"),
        fact(6, "rights", kind="terms", asset="own_operations"),
    ]
    asset, verdict, *_ = decide(facts, PURSUE, route={6})
    assert (asset, verdict) == ("its own data", PURSUE)


def test_a_clear_pass_is_pass_even_if_we_know_little_else():
    blocker = [fact(1, "data", "against"), fact(2, "data", "against")]
    assert decide(blocker, PASS)[1] == PASS


def test_missing_information_never_becomes_pass():
    assert decide([fact(1, "data", asset="own_operations")], PASS)[1] != PASS


def test_weak_evidence_is_not_enough_for_any_verdict():
    assert decide([fact(1, "data", strength="weak", kind="news")], EXPLORE)[1] == UNSURE


def test_the_judge_may_say_that_the_evidence_is_too_thin():
    assert decide(STRONG_COMPANY, UNSURE)[1:] == (UNSURE, decide(STRONG_COMPANY, UNSURE)[2], "")


def test_a_small_side_dataset_does_not_hide_that_customers_own_the_records():
    side = fact(9, "data", strength="moderate", asset="own_operations")
    asset, verdict, *_ = decide([*CUSTOMERS_OWN_IT, side], PASS)
    assert (asset, verdict) == ("customers' data", PASS)


def test_a_right_to_customers_deidentified_data_is_no_right_to_another_dataset():
    facts = [
        *CUSTOMERS_OWN_IT[:2],
        fact(3, "rights", kind="terms", asset="derived_data"),
        fact(4, "data", asset="own_operations"),
    ]
    assert decide(facts, PURSUE, route={3})[1] != PURSUE


def test_deidentified_data_made_from_its_own_records_belongs_to_them():
    facts = [
        fact(1, "data", kind="filing", asset="own_operations"),
        fact(2, "rights", kind="filing", asset="derived_data"),
    ]
    assert decide(facts, PURSUE)[:2] == ("its own data", PURSUE)


def test_a_shop_with_one_nice_sentence_is_not_explore():
    shop = [fact(1, "data", "against"), fact(2, "data", strength="weak"), fact(3, "timing")]
    assert decide(shop, EXPLORE)[1] == PASS


def test_the_follow_up_question_is_never_about_timing():
    known = [fact(n, q) for n, q in enumerate(("data", "rights", "scarcity", "compliance"), 1)]
    assert biggest_gap(weigh(known, TODAY)) != "timing"


def test_a_licence_for_one_asset_never_unlocks_another():
    """ChatGPT's test: customers' records are valuable, only usage figures may be licensed."""
    facts = [
        fact(1, "data", kind="terms", asset="customer_content"),
        fact(2, "data", kind="website", asset="customer_content"),
        fact(3, "rights", "against", kind="terms", asset="customer_content"),
        fact(4, "rights", kind="terms", asset="own_operations"),
        fact(5, "rights", kind="privacy", asset="derived_data"),
        fact(6, "rights", kind="filing", asset="derived_data"),
    ]
    asset, verdict, *_ = decide(facts, PURSUE, route={4})
    assert (asset, verdict) == ("customers' data", EXPLORE)
    assert decide(facts, PURSUE, route={5})[1] == PURSUE


def test_many_pages_about_customers_data_do_not_hide_a_licensable_asset():
    """Gemini's test: a camera maker owns its road videos, but its site talks about software."""
    facts = [
        *(
            fact(n, "data", kind=k, asset="customer_content")
            for n, k in enumerate(("website", "jobs", "terms", "filing"), 1)
        ),
        fact(5, "rights", "against", kind="terms", asset="customer_content"),
        fact(6, "data", kind="website", asset="own_operations"),
        fact(7, "rights", kind="terms", asset="own_operations"),
        fact(8, "compliance", kind="privacy"),
    ]
    assert decide(facts, PURSUE, route={7})[:2] == ("its own data", PURSUE)


def test_a_quiet_company_without_news_can_still_be_explored():
    """Gemini's test: 170 private radiology clinics with no layoffs, no filings and no news."""
    quiet = [
        fact(1, "data", asset="own_operations"),
        fact(2, "scarcity", strength="moderate", asset="own_operations"),
    ]
    assert decide(quiet, EXPLORE)[1] == EXPLORE
    loud = [fact(1, "data", strength="weak"), fact(2, "timing", kind="news")]
    assert decide(loud, EXPLORE)[1] == UNSURE


def test_a_contract_that_closes_the_only_asset_leaves_no_maybe():
    assert decide(CUSTOMERS_OWN_IT, EXPLORE)[1] == PASS


def test_news_about_a_data_deal_keeps_a_closed_door_open_but_proves_nothing():
    """Gemini's test: standard terms say "processor", the newspapers report a licensing deal."""
    news = fact(9, "rights", kind="news", asset="customer_content")
    assert decide([*CUSTOMERS_OWN_IT, news], EXPLORE)[1] == EXPLORE
    assert decide([*CUSTOMERS_OWN_IT, news], PURSUE, route={9})[1] != PURSUE


def test_a_specific_contract_beats_a_general_statement():
    """Gemini's Adobe test: a licence for stock photos says nothing about the customers' files."""
    facts = [
        fact(1, "data", kind="website", asset="customer_content"),
        fact(2, "rights", "against", kind="terms", asset="customer_content"),
        fact(3, "rights", kind="terms", asset="whole_company"),
        fact(4, "rights", strength="moderate", kind="filing", asset="whole_company"),
        fact(5, "scarcity", kind="website", asset="customer_content"),
    ]
    asset, weighed = weigh_best_asset(facts, TODAY)
    assert (asset, weighed["rights"].supports) == ("customers' data", 0)
    assert decide(facts, PURSUE, route={3, 4})[1] == EXPLORE  # The statement stays a question.
    assert decide(facts, PASS)[1] == PASS
    # Without that contract the same general statement counts.
    assert decide([f for f in facts if f.number != 2], PURSUE, route={3})[1] == PURSUE


def test_data_that_anyone_can_download_is_never_pursued():
    """Gemini's Common Voice test: a huge, clearly licensed voice collection that is free."""
    facts = [
        fact(1, "data", kind="website", asset="own_operations"),
        fact(2, "rights", kind="terms", asset="own_operations"),
        fact(3, "scarcity", "against", kind="website", asset="own_operations"),
    ]
    assert decide(facts, PURSUE, route={2})[1] != PURSUE
    assert decide(facts, PASS)[1] == PASS


def test_a_weak_remark_in_the_news_does_not_cancel_an_annual_report():
    facts = [
        fact(1, "data", kind="filing", asset="own_operations"),
        fact(2, "rights", kind="filing", asset="whole_company"),
        fact(3, "scarcity", kind="filing", asset="own_operations"),
        fact(4, "compliance", strength="moderate", kind="filing"),
        fact(5, "rights", "against", "weak", "news", asset="own_operations"),
    ]
    verdict, points = decide(facts, PURSUE, route={2})[1:3]
    assert (verdict, round(points, 2)) == (PURSUE, 0.62)
