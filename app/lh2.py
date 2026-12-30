"""What LH2 AI Labs looks for, and how well a company matches it.

Researched on 30 December 2026. Every quote below was on the linked page on that day. LH2 names no
partner, client or deal in public, so the examples are entries of its own data catalog. The finance
and legal rows of that catalog are left out, because LH2 calls them "illustrative". LH2 Holdings, a
media company, is somebody else.

The match says who to contact first. It never changes a verdict or a score.
"""

from typing import Literal

from pydantic import Field

from app import llm
from app.quotes import unquoted_amounts

HIGH, MEDIUM, LOW, UNKNOWN = "HIGH", "MEDIUM", "LOW", "UNKNOWN"
PUBLIC, ASSUMED = "from LH2's public pages", "my assumption"
HOME, DATA, ABOUT = "https://lh2.ai/", "https://lh2.ai/data", "https://lh2.ai/about"
# Job boards show copies of LH2's own job posts.
JOB = "https://freehire.me/jobs/ai-data-partnerships-lead-iit-nit-iim-xlri-fms-lh2-ai-labs-235aultj"

# The first two decide most: without the right field and real work records there is no match.
CRITERIA = {
    "field": {
        "name": "It works in a field that LH2 covers",
        "basis": PUBLIC,
        "quote": "Data, talent and environments across five verticals",
        "url": HOME,
    },
    "records": {
        "name": "Its data was made in real daily work",
        "basis": PUBLIC,
        "quote": "Hospitals, enterprises, and factories license the data they already generate",
        "url": DATA,
    },
    "company": {
        "name": "It is a kind of company that LH2 looks for",
        "basis": PUBLIC,
        "quote": "startups, established technology companies, research organisations and distressed "
        "or wound-down businesses",
        "url": JOB,
    },
    "unsold": {
        "name": "Its data was not sold or published before",
        "basis": PUBLIC,
        "quote": "We license data that has never been sold before",
        "url": ABOUT,
    },
    "scale": {
        "name": "It has a large amount of data",
        "basis": ASSUMED,  # LH2 shows the sizes of its datasets, but names no minimum.
        "quote": "",
        "url": "",
    },
}
CORE = ("field", "records")
HIGH_FROM = 3  # Both core answers, and at least one more yes than no.

# The first five are LH2's verticals. Construction comes from a job post, factories from its pages.
FIELDS = {
    "code": "software and code data",
    "company operations": "company operations data",
    "medical": "medical data",
    "audio": "speech and audio data",
    "finance and legal": "finance and legal data",
    "construction": "building and construction data",
    "factory": "factory and robotics data",
    "other": "data outside LH2's fields",
    "unknown": "field not clear",
}

EXAMPLES = [
    {
        "name": "LH2's private codebases",
        "what": "LH2 offers code of private companies with its full review history.",
        "quote": "700+ repos · ~80M LOC",
        "url": DATA,
    },
    {
        "name": "LH2's records of a freight company",
        "what": "LH2 offers emails, finance books and system data of an active logistics company.",
        "quote": "Enterprise logistics · B2B freight",
        "url": DATA,
    },
    {
        "name": "LH2's records of an online education marketplace",
        "what": "LH2 offers emails, chats and customer system data of an active company.",
        "quote": "EdTech marketplace · ~100M visits/yr",
        "url": DATA,
    },
    {
        "name": "LH2's records of a closed app company",
        "what": "LH2 offers the documents of a consumer app company that shut down.",
        "quote": "Consumer super-app · multi-service",
        "url": DATA,
    },
    {
        "name": "LH2's cancer dataset",
        "what": "LH2 offers linked genetic, image and clinical records of cancer patients.",
        "quote": "Oncology multimodal corpus",
        "url": DATA,
    },
    {
        "name": "LH2's skin disease dataset",
        "what": "LH2 offers photos, prescriptions and lab results of patients over many visits.",
        "quote": "Dermatology, longitudinal",
        "url": DATA,
    },
    {
        "name": "LH2's dental X-ray dataset",
        "what": "LH2 is collecting X-rays from clinics, with the conditions marked on them.",
        "quote": "Dental OPG X-rays, annotated",
        "url": DATA,
    },
    {
        "name": "LH2's narration and podcast dataset",
        "what": "LH2 offers long recordings with transcripts, owned by the seller.",
        "quote": "Narration & podcasts - owned IP",
        "url": DATA,
    },
    {
        "name": "LH2's conversation dataset",
        "what": "LH2 offers talks between two speakers in many languages.",
        "quote": "Dual-speaker conversations",
        "url": DATA,
    },
]

PROMPT = """

LH2 MATCH
Decide the verdict first, by the rules above. Then fill lh2_match. It only helps LH2 to choose whom \
to contact first. It never makes a verdict better or worse, and who owns the data is not judged here.
Answer yes or no only if checked facts prove it, and give their numbers. In every other case answer \
unknown. A missing fact is never a no.
- field: what its most valuable data is about. medical: patients, scans, laboratory or genetic \
results. code: software and its reviews. company operations: emails, documents, tickets, logistics \
and customer systems. audio: speech, calls, recordings. finance and legal: audits, filings, \
contracts, payments. construction: building plans and models. factory: machines, sensors, robots. \
other: only if none of these fits.
- records: yes if the data was made in real daily work, such as patient records, code with its \
reviews, internal documents, calls or machine recordings. No if it is only public text, marketing \
or usage statistics.
- company: yes for a hospital, clinic, laboratory, health insurer, health software vendor, \
construction or engineering firm, factory, technology company, startup, research organisation or a \
business that closed down. No for a data broker or a labelling service.
- unsold: no if a fact shows that this data is already sold, licensed or public. Yes only if a fact \
shows that it stayed private.
- scale: yes if a fact gives an amount like those of LH2: 10,000 patients, 500 hours of speech, \
500,000 lines of code or many years of company records. No if a fact gives a much smaller amount.
- example: the number of the most similar LH2 dataset, or 0 if none is really similar. The same \
kind of record counts, not only the same field.
- why_similar: one plain sentence without numbers. Empty if example is 0.
LH2 datasets:
""" + "\n".join(f"{n}. {e['name']}: {e['what']}" for n, e in enumerate(EXAMPLES, 1))


class Criterion(llm.Answer):
    answer: Literal["yes", "no", "unknown"]
    facts: list[int] = Field(description="Numbers of the facts that prove this. Empty if unknown")


class FieldOfData(llm.Answer):
    answer: Literal[
        "code",
        "company operations",
        "medical",
        "audio",
        "finance and legal",
        "construction",
        "factory",
        "other",
        "unknown",
    ]
    facts: list[int] = Field(description="Numbers of the facts that prove this. Empty if unknown")


class Match(llm.Answer):
    field: FieldOfData
    records: Criterion
    company: Criterion
    unsold: Criterion
    scale: Criterion
    example: int
    why_similar: str


def check(match: Match, quotes: dict[int, str]) -> dict:
    """What we save. `quotes` holds the checked facts, by number: an answer without one is open."""
    # The AI only names a number, so it cannot invent a dataset, a partner or a deal.
    example = EXAMPLES[match.example - 1] if 1 <= match.example <= len(EXAMPLES) else None
    criteria, field = {}, "unknown"
    for key in CRITERIA:
        said = getattr(match, key)
        facts = [number for number in dict.fromkeys(said.facts) if number in quotes]
        answer = said.answer if facts else "unknown"
        if key == "field":
            # "Like LH2's cancer data" and "not a field of LH2" cannot both be true.
            field = "unknown" if answer == "other" and example else answer
            answer = {"other": "no", "unknown": "unknown"}.get(field, "yes")
        criteria[key] = {"answer": answer, "facts": facts if answer != "unknown" else []}
    why = match.why_similar if example else ""
    if unquoted_amounts([why], list(quotes.values())):
        why = ""
    return {
        "priority": priority({key: part["answer"] for key, part in criteria.items()}),
        "field": field,
        "criteria": criteria,
        "example": example,
        "why_similar": why,
    }


def already_sold(match: dict, fact: int) -> None:
    """LH2 looks for data that was never sold. A checked quote about a sale settles that question."""
    match["criteria"]["unsold"] = {"answer": "no", "facts": [fact]}
    match["priority"] = priority({key: part["answer"] for key, part in match["criteria"].items()})


def priority(answers: dict[str, str]) -> str:
    """Set by code. A yes adds one point, a no takes one away, and an unknown does neither."""
    core = [answers[key] for key in CORE]
    if "no" in core:
        return LOW
    if "unknown" in core:
        return UNKNOWN
    said = list(answers.values())
    return HIGH if said.count("yes") - said.count("no") >= HIGH_FROM else MEDIUM
