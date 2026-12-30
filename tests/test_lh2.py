"""The match with LH2 only sets who to contact first. The verdict must never feel it."""

from datetime import UTC, datetime

import pytest

from app import judge, lh2, report, views
from app.score import EXPLORE, PASS, PURSUE
from tests.test_judge import GOOD_FACTS, TODAY, answer, lh2_match

QUOTES = {1: "1.2 million consultations", 2: "We license our recordings"}


def check(**changes):
    return lh2.check(lh2.Match.model_validate(lh2_match("yes", [1], "medical") | changes), QUOTES)


@pytest.mark.parametrize(
    ("field", "records", "company", "unsold", "scale", "expected"),
    [
        ("yes", "yes", "yes", "unknown", "unknown", "HIGH"),
        ("yes", "yes", "yes", "no", "yes", "HIGH"),
        ("yes", "yes", "unknown", "unknown", "unknown", "MEDIUM"),
        ("yes", "yes", "yes", "no", "unknown", "MEDIUM"),
        ("no", "yes", "yes", "yes", "yes", "LOW"),
        ("yes", "no", "yes", "yes", "yes", "LOW"),
        ("unknown", "yes", "yes", "yes", "yes", "UNKNOWN"),
        ("unknown", "unknown", "unknown", "unknown", "unknown", "UNKNOWN"),
    ],
)
def test_code_sets_the_priority(field, records, company, unsold, scale, expected):
    answers = dict(zip(lh2.CRITERIA, (field, records, company, unsold, scale), strict=True))
    assert lh2.priority(answers) == expected


def test_an_unknown_is_never_worse_than_a_no():
    order = [lh2.LOW, lh2.UNKNOWN, lh2.MEDIUM, lh2.HIGH]
    for key in ("company", "unsold", "scale"):
        known = dict.fromkeys(lh2.CRITERIA, "yes")
        with_unknown, with_no = (lh2.priority(known | {key: a}) for a in ("unknown", "no"))
        assert order.index(with_unknown) >= order.index(with_no)


def test_an_answer_without_a_checked_fact_is_open():
    unproven = {"answer": "no", "facts": [7]}  # There is no fact 7.
    match = check(records=unproven, field={"answer": "medical", "facts": []})
    assert match["criteria"]["records"] == {"answer": "unknown", "facts": []}
    assert (match["field"], match["priority"]) == ("unknown", "UNKNOWN")


@pytest.mark.parametrize("number", [-1, 0, len(lh2.EXAMPLES) + 1, 999])
def test_an_example_that_is_not_in_the_list_is_refused(number):
    match = check(example=number)
    assert (match["example"], match["why_similar"]) == (None, "")


def test_two_answers_that_contradict_each_other_leave_the_field_open():
    outside = {"answer": "other", "facts": [1]}
    assert (check(field=outside)["field"], check(field=outside)["priority"]) == ("other", "LOW")
    match = check(field=outside, example=5)
    assert (match["field"], match["priority"]) == ("unknown", "UNKNOWN")


def test_an_example_is_shown_without_invented_numbers():
    assert check(example=6)["example"]["name"] == "LH2's skin disease dataset"
    assert check(example=6, why_similar="Both hold 9 million scans.")["why_similar"] == ""


def test_every_public_criterion_and_example_has_a_quote_and_a_link():
    assert 4 <= len(lh2.CRITERIA) <= 6
    for part in (*lh2.CRITERIA.values(), *lh2.EXAMPLES):
        assumed = part.get("basis") == lh2.ASSUMED
        assert (
            bool(part["quote"]) is not assumed and part["url"].startswith("https://") is not assumed
        )


@pytest.mark.parametrize(("verdict", "route"), [(PURSUE, [2]), (EXPLORE, [])])
async def test_the_match_never_changes_the_verdict_or_the_score(saved_ai, verdict, route):
    saved_ai.answers["Doubts"] = {"doubts": [], "unproven": []}
    results = []
    for match in (
        lh2_match("yes", [1], "medical", 6),
        lh2_match("no", [1], "other"),
        lh2_match(),
    ):
        saved_ai.answers["Judgment"] = answer(verdict, [1, 2], route) | {"lh2_match": match}
        results.append(await judge.judge("Acme", "", GOOD_FACTS, TODAY))
    assert [result.lh2["priority"] for result in results] == ["HIGH", "LOW", "UNKNOWN"]
    assert len({(result.verdict, result.score, result.corrected) for result in results}) == 1
    # Two questions for each company, as before: one to the judge and one to the second AI.
    assert [name for name, _ in saved_ai.asked] == ["Judgment", "Doubts"] * 3


def result_with(verdict, match):
    return {
        "verdict_id": 1, "verdict": verdict, "score": 0.5, "status": "done", "problem": "",
        "domain": "acme.com", "note": "", "company_id": 1, "checked_at": datetime.now(UTC),
        "report": {"judgment": None, "corrected": ""} | ({"lh2": match} if match else {}),
    }  # fmt: skip


def test_the_sheet_shows_the_priority_only_for_companies_to_contact():
    def cell(verdict, match):
        return report.make_cells(result_with(verdict, match), [])["LH2 priority"]

    assert cell(PURSUE, check(example=6)) == (
        "HIGH: medical data, similar to LH2's skin disease dataset"
    )
    assert cell(EXPLORE, check()) == "HIGH: medical data, no similar example found"
    assert cell(PASS, check(example=6)) == "Not used, because the verdict is PASS"
    assert cell(PURSUE, None) == ""  # A result from before the match was built.


def test_the_page_shows_old_and_new_results():
    assert views.show_match({"judgment": None}, PURSUE) is None
    assert views.show_match(None, None) is None
    shown = views.show_match({"lh2": check(example=6)}, PASS)
    assert (shown["priority"], shown["is_used"], shown["field"]) == ("HIGH", False, "medical data")
    assert [part["answer"] for part in shown["criteria"]] == ["yes"] * 5
    assert shown["criteria"][0]["url"] == "https://lh2.ai/"
