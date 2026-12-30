"""A short label for a company that already gave data to others. Code sets it, never the AI.

It rests on one checked quote and it never changes a verdict. There is no badge for "found nothing",
because silence is not a point against a company.
"""

from app.score import CONTRACTS, NOT_AN_ASSET, Fact, asset_groups

LICENSES, SHARED = "Already licenses data", "Shared data before"
MEANS = {
    LICENSES: "A contract, a filing or its own website says that others already get this data. LH2 "
    "looks for data that was never sold before, so this can also speak against a match.",
    SHARED: "Researchers or partners worked with its data. That is no licence to use it.",
}
OFFICIAL = CONTRACTS | {"website"}


def find(facts: list[Fact], asset: str, struck: dict[int, str]) -> dict | None:
    """`asset` is the data that the verdict is about."""
    good = [f for f in facts if f.number not in struck and f.asset not in NOT_AN_ASSET]
    same_data = asset_groups(good).get(asset, set())
    licences = [
        fact
        for fact in good
        if fact.rule == "licenses_data_now" and fact.kind in OFFICIAL and fact.asset in same_data
    ]
    if licences:
        return make(LICENSES, licences[0])
    shared = [fact for fact in good if fact.rule == "shared_for_research"]
    return make(SHARED, shared[0]) if shared else None


def make(name: str, fact: Fact) -> dict:
    return {
        "name": name,
        "means": MEANS[name],
        "fact": fact.number,
        "quote": fact.quote,
        "url": fact.url,
        "kind": fact.kind,
    }
