"""Turns verified facts into an evidence score, and blocks verdicts the facts do not allow."""

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

WEIGHTS = {"data": 0.30, "rights": 0.25, "scarcity": 0.15, "compliance": 0.15, "timing": 0.15}
STRENGTH = {"weak": 0.5, "moderate": 1.0, "strong": 2.0}
# How much each kind of source can really tell about each question.
SOURCE = {
    "legal": {"data": 0.8, "rights": 1.0, "scarcity": 0.5, "compliance": 1.0, "timing": 0.3},
    "website": {"data": 0.8, "rights": 0.5, "scarcity": 0.8, "compliance": 0.8, "timing": 0.5},
    "filing": {"data": 1.0, "rights": 0.8, "scarcity": 0.8, "compliance": 0.8, "timing": 1.0},
    "jobs": {"data": 0.8, "rights": 0.2, "scarcity": 0.5, "compliance": 0.5, "timing": 1.0},
    "news": {"data": 0.6, "rights": 0.4, "scarcity": 0.6, "compliance": 0.4, "timing": 1.0},
    "papers": {"data": 0.6, "rights": 0.2, "scarcity": 0.4, "compliance": 0.4, "timing": 0.3},
    "datasets": {"data": 0.6, "rights": 0.2, "scarcity": 1.0, "compliance": 0.4, "timing": 0.3},
}
SOURCE["privacy"] = SOURCE["terms"] = SOURCE["legal"]
CONTRACTS = {"terms", "privacy", "legal", "filing"}
NO_PROOF_OF_RIGHTS = {"jobs", "news", "papers", "datasets"}
BLOCKERS = ("data", "rights", "scarcity")  # Each of these alone can end a deal.

# A company can hold several kinds of data, each with its own owner. Data, Rights and Scarcity
# are therefore weighed per asset: owning worthless usage statistics must never cancel the fact
# that customers own the valuable records.
PER_ASSET = {"data", "rights", "scarcity"}
NOT_AN_ASSET = {"service_telemetry", "website_visitors"}
MIN_ASSET_DATA = 0.6  # About one moderate fact. Less is not enough to call it an asset.
SERIOUS = 1.5  # About one strong fact.
OLD_DAYS = 365
MIN_SCORE = 0.35

PURSUE, EXPLORE, PASS = "PURSUE", "EXPLORE", "PASS"
UNSURE = "INSUFFICIENT EVIDENCE"


@dataclass
class Fact:
    number: int
    question: str
    direction: str  # for or against
    strength: str
    quote: str
    claim: str
    kind: str
    url: str
    source: str
    day: date | None = None
    asset: str = "whole_company"
    signal_id: int = 0
    rule: str = ""  # For the question rights: the kind of rule, named in extract.py.

    @property
    def label(self) -> str:
        return f"F{self.number}"


@dataclass
class Weighed:
    """The evidence for and against one question."""

    supports: float = 0.0
    opposes: float = 0.0

    @property
    def total(self) -> float:
        return self.supports + self.opposes

    @property
    def certainty(self) -> float:
        if not self.total:
            return 0.0
        return (1 - math.exp(-self.total)) * abs(self.supports - self.opposes) / self.total


def asset_groups(facts: list[Fact]) -> dict[str, set[str]]:
    if "customer_content" not in {fact.asset for fact in facts}:
        # No customers' records in sight, so the de-identified data is made from its own.
        return {"its own data": {"own_operations", "derived_data"}}
    return {
        "customers' data": {"customer_content", "derived_data"},
        "its own data": {"own_operations"},
    }


def weigh_best_asset(facts: list[Fact], today: date) -> tuple[str, dict[str, Weighed]]:
    """Weighs every asset on its own and returns the one with the best chance of a licence."""
    present = {fact.asset for fact in facts if fact.question == "data" and fact.direction == "for"}
    options = {}
    for name, classes in asset_groups(facts).items():
        weighed = weigh(facts_about(name, facts), today)
        if present & classes and weighed["data"].supports >= MIN_ASSET_DATA:
            options[name] = weighed
    if not options:
        return "", weigh(facts_about("", facts), today)
    # A small side dataset must not hide that customers own the valuable one, unless a contract
    # shows that it can be licensed: the number of pages about an asset is not its value.
    richest = max(weighed["data"].supports for weighed in options.values())
    options = {
        name: weighed
        for name, weighed in options.items()
        if weighed["data"].supports > richest / 2
        or weighed["rights"].supports > weighed["rights"].opposes
    }

    def chance(name: str) -> tuple[float, float]:
        rights = options[name]["rights"]
        return rights.supports - rights.opposes, options[name]["data"].supports

    best = max(options, key=chance)
    return best, options[best]


def facts_about(asset: str, facts: list[Fact]) -> list[Fact]:
    """The facts that count for one asset. Without an asset, everything but low-value data."""
    if not asset:
        return [fact for fact in facts if fact.asset not in NOT_AN_ASSET]
    classes = asset_groups(facts)[asset]
    return [fact for fact in facts if belongs(fact, classes)]


def belongs(fact: Fact, classes: set[str]) -> bool:
    return fact.question not in PER_ASSET or fact.asset in classes | {"whole_company"}


def weigh(facts: list[Fact], today: date) -> dict[str, Weighed]:
    groups: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for fact in facts:
        if fact.question in WEIGHTS and not is_empty_proof(fact, facts):
            points = STRENGTH[fact.strength] * SOURCE[fact.kind][fact.question]
            if fact.question == "timing" and fact.day and (today - fact.day).days > OLD_DAYS:
                points /= 2
            groups[fact.question, fact.direction, fact.source].append(points)
    weighed = {question: Weighed() for question in WEIGHTS}
    for (question, direction, _), points in groups.items():
        # Repeats from one source count half, then a quarter. Strongest first, so order never matters.
        added = sum(value / 2**n for n, value in enumerate(sorted(points, reverse=True)))
        if direction == "for":
            weighed[question].supports += added
        else:
            weighed[question].opposes += added
    return weighed


def is_empty_proof(fact: Fact, facts: list[Fact]) -> bool:
    """Rights that somebody mentions, but that this fact cannot prove for the data in question."""
    if fact.question != "rights" or fact.direction != "for":
        return False
    # As in contract law, a specific rule beats a general one: "we license data" in an annual
    # report does not undo the contract that keeps exactly these records for the customers.
    overruled = fact.asset == "whole_company" and any(
        other.question == "rights"
        and other.direction == "against"
        and other.strength == "strong"
        and other.kind in CONTRACTS
        and other.asset not in NOT_AN_ASSET | {"whole_company"}
        for other in facts
    )
    return overruled or fact.kind in NO_PROOF_OF_RIGHTS


def evidence_score(verdict: str, weighed: dict[str, Weighed]) -> float:
    if verdict == PASS:
        # A pass rests on its stronger blocker, not on how much else we know.
        return max(
            weighed[q].certainty if weighed[q].opposes > weighed[q].supports else 0.0
            for q in BLOCKERS
        )
    return sum(
        weight * weighed[question].certainty
        for question, weight in WEIGHTS.items()
        # Bad news can never raise the score of a PURSUE.
        if verdict != PURSUE or weighed[question].supports > weighed[question].opposes
    )


def allowed_verdicts(
    facts: list[Fact], weighed: dict[str, Weighed], licensing_route: set[int]
) -> list[str]:
    """Every verdict that the facts about one asset allow."""
    data, rights, scarcity = weighed["data"], weighed["rights"], weighed["scarcity"]
    has_route = any(
        fact.number in licensing_route
        and fact.question == "rights"
        and fact.direction == "for"
        and fact.strength != "weak"  # A hint is not a route.
        and fact.asset not in NOT_AN_ASSET
        and not is_empty_proof(fact, facts)
        for fact in facts
    )
    # A serious legal problem, or data that anyone can download, ends a deal that looks possible.
    forbidden = any(
        weighed[q].opposes >= SERIOUS and weighed[q].opposes > weighed[q].supports
        for q in ("compliance", "scarcity")
    )
    allowed = []
    valuable = data.supports > data.opposes
    if valuable and has_route and rights.supports > rights.opposes and not forbidden:
        allowed.append(PURSUE)
    # A contract that keeps the data for its owners, with nothing on the other side, is an answer.
    # A mention without proof, such as news about a data deal, still keeps the door open.
    hint = any(fact.question == "rights" and fact.direction == "for" for fact in facts)
    closed = rights.opposes >= SERIOUS and not hint
    if data.supports >= max(data.opposes, MIN_ASSET_DATA) and not closed:
        allowed.append(EXPLORE)
    freely_available = scarcity.opposes >= SERIOUS and scarcity.opposes > scarcity.supports
    if data.opposes > data.supports or rights.opposes > rights.supports or freely_available:
        allowed.append(PASS)
    return [verdict for verdict in allowed if is_enough(verdict, weighed)]


def is_enough(verdict: str, weighed: dict[str, Weighed]) -> bool:
    """Timing says when to call, not what we know: a quiet company with good data still counts."""
    if verdict == PASS:
        return evidence_score(verdict, weighed) >= MIN_SCORE
    without_timing = evidence_score(verdict, weighed | {"timing": Weighed()})
    return without_timing / (1 - WEIGHTS["timing"]) >= MIN_SCORE


def settle(
    chosen: str, facts: list[Fact], weighed: dict[str, Weighed], licensing_route: set[int]
) -> tuple[str, float, str]:
    """Returns the final verdict, its score, and why the model's choice was changed, if it was."""
    allowed = allowed_verdicts(facts, weighed, licensing_route)
    if chosen in allowed or chosen == UNSURE:
        return chosen, evidence_score(chosen, weighed), ""
    for verdict in (EXPLORE, PASS):  # The closest honest verdict.
        if verdict in allowed:
            return verdict, evidence_score(verdict, weighed), why_not(chosen)
    return UNSURE, evidence_score(UNSURE, weighed), why_not(chosen)


def why_not(chosen: str) -> str:
    return {
        PURSUE: "PURSUE needs scarce data, a verified route to a licence and no serious legal problem",
        EXPLORE: "EXPLORE needs valuable data that no contract closes off",
        PASS: "PASS needs a verified blocker that outweighs the rest",
    }[chosen]


def biggest_gap(weighed: dict[str, Weighed]) -> str:
    """The topic of the follow-up question. Nobody answers "are you in trouble?", so no Timing."""
    questions = [question for question in WEIGHTS if question != "timing"]
    return max(
        questions, key=lambda question: WEIGHTS[question] * (1 - weighed[question].certainty)
    )
