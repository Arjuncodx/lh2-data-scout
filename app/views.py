"""Turns saved results into what the web pages show: plain words, no internal names."""

from datetime import UTC, datetime
from urllib.parse import quote

from app import lh2, report
from app.score import EXPLORE, PASS, PURSUE, UNSURE, WEIGHTS

CONTEXT = 320  # How much of the saved page to show around a quote.
MAX_EXAMPLE = 240  # A longer sentence does not fit on the first page.
VERDICTS = {
    PURSUE: {"word": "Pursue", "mark": "for", "means": "Worth a first conversation now"},
    EXPLORE: {
        "word": "Explore",
        "mark": "open",
        "means": "Valuable data, but a key answer is open",
    },
    PASS: {"word": "Pass", "mark": "against", "means": "A verified fact blocks a deal"},
    UNSURE: {
        "word": "Not enough evidence",
        "mark": "none",
        "means": "Public pages do not show what data it has",
    },
}
QUESTIONS = {
    "data": "Valuable private data",
    "rights": "Right to license it to others",
    "scarcity": "Hard to get elsewhere",
    "compliance": "Safe and lawful to share",
    "timing": "A reason to call now",
}
MEANINGS = {
    "data": "The company holds records that nobody can simply download.",
    "rights": "A contract, a filing or an official page shows that it may license them.",
    "scarcity": "The same data is hard to find or to make somewhere else.",
    "compliance": "The way it shares data protects people and follows the law.",
    "timing": "Something happened lately that makes a call welcome now.",
}
STRENGTHS = {"strong": "Direct proof", "moderate": "Supporting proof", "weak": "Weak hint"}
KINDS = {
    "website": "Website",
    "privacy": "Privacy notice",
    "terms": "Contract or terms",
    "filing": "Company filing",
    "jobs": "Job post",
    "news": "News",
    "papers": "Research paper",
    "datasets": "Open dataset",
}
STATUSES = {
    "ok": "Read",
    "empty": "Nothing found",
    "blocked": "Refused us, so we left",
    "failed": "Did not open",
}
ASSETS = {
    "customer_content": "customers’ records",
    "derived_data": "de-identified customer data",
    "own_operations": "the company’s own data",
    "service_telemetry": "usage statistics",
    "website_visitors": "website visitors",
    "whole_company": "the whole company",
}
OWNERS = {
    "company": "The company",
    "customers": "Its customers",
    "shared": "Shared",
    "unknown": "Not stated publicly",
}
TRAINING = {
    "allowed": ("for", "Allowed"),
    "forbidden": ("against", "Forbidden"),
    "not stated": ("none", "Not stated publicly"),
}


def company_line(result: dict) -> dict:
    """One company in the list, and in GET /api/companies."""
    judgment = (result["report"] or {}).get("judgment") or {}
    return {
        "id": result["company_id"],
        "name": result["name"],
        "domain": result["domain"],
        "status": report.status_text(result),
        "verdict": result["verdict"],
        "evidence_score": round(result["score"], 2) if result["verdict"] else None,
        "what_they_have": judgment.get("what_they_have", ""),
        "recommendation": judgment.get("recommendation", ""),
        "follow_up_question": judgment.get("follow_up_question", ""),
        "lh2_priority": ((result["report"] or {}).get("lh2") or {}).get("priority"),
        "badge": show_badge(result["report"]),
        "checked_at": result["checked_at"],
    }


def show_badge(saved: dict | None) -> dict | None:
    """The label with its quote and link. Verdicts from before it was built have none."""
    badge = (saved or {}).get("badge")
    if not badge:
        return None
    kept = {key: badge[key] for key in ("name", "means", "quote")}
    return kept | {
        "place": KINDS[badge["kind"]],
        "link": link_to_quote(badge["url"], badge["quote"]),
    }


def company_details(result: dict, facts: list[dict], signals: list[dict]) -> dict:
    """GET /api/companies/{id}: the full verdict with its evidence."""
    kept = ("number", "question", "direction", "strength", "asset", "claim", "quote", "url", "kind")
    return company_line(result) | {
        "report": result["report"],
        "lh2_match": show_match(result["report"], result["verdict"]),
        "facts": [{key: fact[key] for key in (*kept, "day", "struck")} for fact in facts],
        "sources": [
            {key: signal[key] for key in ("kind", "url", "status", "detail", "fetched_at")}
            for signal in signals
        ],
    }


def dossier(result: dict, facts: list[dict], signals: list[dict]) -> dict:
    saved = result["report"]
    judgment = saved["judgment"] or {}
    verdict = result["verdict"]
    shown = [show_fact(fact, saved.get("reworded", {})) for fact in facts]
    good = [fact for fact in shown if not fact["struck"]]
    for fact in good:
        fact["counted"] = fact["number"] in saved.get("counted", [fact["number"]])
    sides = ("against", "for") if verdict == PASS else ("for", "against")
    return {
        "verdict": VERDICTS[verdict],
        "is_pass": verdict == PASS,
        "score": round(result["score"] * 100),
        "checked": day(result["checked_at"]),
        "note": result["note"],
        "asset": saved["asset"],
        "corrected": saved["corrected"],
        "unconfirmed": saved.get("unconfirmed", []),  # Older verdicts do not have it.
        "revised": saved.get("revised", False),
        "judgment": judgment,
        "training": TRAINING[judgment.get("ai_training", {}).get("answer", "not stated")],
        "owners": OWNERS,
        "questions": [
            show_question(key, saved["questions"][key], good, sides, key == saved["gap"])
            for key in WEIGHTS
        ],
        "lh2": show_match(saved, verdict),
        "environment_facts": [fact for fact in good if fact["question"] == "environment"],
        "struck": [fact for fact in shown if fact["struck"]],
        "dropped": saved["dropped"],
        "extracted": saved["extracted"],
        "used": len(good),
        "sources": [show_signal(signal) for signal in signals],
        "read": sum(signal["status"] == "ok" for signal in signals),
        "models": saved["models"],
        "has_picture": any(signal["has_picture"] for signal in signals),
        "brief": brief(result, judgment),
    }


def example(result: dict, facts: list[dict], signals: list[dict]) -> dict | None:
    """One sentence that carries a verdict, on its page, and what the checks did with the rest."""
    whole = dossier(result, facts, signals)
    proof = [
        fact
        for question in whole["questions"]
        for side, shown in question["sides"]
        for fact in shown
        if side == "for" and fact["counted"] and len(fact["quote"]) <= MAX_EXAMPLE
    ]
    if not proof:
        return None
    best = max(proof, key=lambda f: (report.STRENGTH[f["strength"]], f["question"] == "data"))
    kept = ("quote", "before", "after", "link", "site", "kind_name", "claim")
    return {
        "company": company_line(result),
        "fact": {key: best[key] for key in kept},
        "read": whole["read"],
        "extracted": whole["extracted"],
        "dropped": len(whole["dropped"]),
        "struck": len(whole["struck"]),
        "used": whole["used"],
        "models": whole["models"],
        "score": whole["score"],
    }


def sum_up(part: dict, facts: list[dict]) -> tuple[str, str]:
    """The pen for one question, and the answer in words."""
    supports, opposes = part["supports"], part["opposes"]
    if not supports + opposes:
        return "none", "Only proof about other data" if facts else "No public proof"
    if supports and opposes and min(supports, opposes) * 2 > max(supports, opposes):
        return "open", "The evidence disagrees"
    if supports > opposes:
        return "for", "Speaks for a deal"
    return "against", "Speaks against a deal"


def show_question(key: str, part: dict, facts: list[dict], sides: tuple, is_gap: bool) -> dict:
    mine = [fact for fact in facts if fact["question"] == key]
    mark, answer = sum_up(part, mine)
    return {
        "key": key,
        "name": QUESTIONS[key],
        "mark": mark,
        "answer": answer,
        "points": round(part["points"] * 100),
        "weight": round(part["weight"] * 100),
        "filled": round(100 * part["points"] / part["weight"]),
        "sides": [(side, [f for f in mine if f["direction"] == side]) for side in sides],
        "is_gap": is_gap,
    }


def show_fact(fact: dict, reworded: dict) -> dict:
    before, after = around(fact["text"], fact["quote"])
    shown = {key: value for key, value in fact.items() if key != "text"}
    return shown | {
        "kind_name": KINDS[fact["kind"]],
        "strength_name": STRENGTHS[fact["strength"]],
        "asset_name": ASSETS[fact["asset"]],
        "site": fact["url"].split("/")[2].removeprefix("www.") if "://" in fact["url"] else "",
        "date": day(fact["day"]) if fact["day"] else "",
        "link": link_to_quote(fact["url"], fact["quote"]),
        "before": before,
        "after": after,
        "was": reworded.get(str(fact["number"]), ""),
    }


def show_match(saved: dict | None, verdict: str | None) -> dict | None:
    """How well the company matches LH2. Nothing for results from before this was built."""
    match = (saved or {}).get("lh2")
    if not match:
        return None
    return {
        "priority": match["priority"],
        "is_used": verdict in (PURSUE, EXPLORE),
        "field": lh2.FIELDS[match["field"]],
        "criteria": [
            lh2.CRITERIA[key] | {"key": key} | part for key, part in match["criteria"].items()
        ],
        "example": match["example"],
        "why_similar": match["why_similar"],
    }


def show_signal(signal: dict) -> dict:
    return signal | {
        "kind_name": KINDS[signal["kind"]],
        "status_name": STATUSES[signal["status"]],
        "when": clock(signal["fetched_at"]),
    }


def around(page: str, quoted: str) -> tuple[str, str]:
    """The words before and after a quote on the saved page."""
    start = page.find(quoted)
    if start < 0:
        return "", ""
    end = start + len(quoted)
    before, after = page[max(0, start - CONTEXT) : start], page[end : end + CONTEXT]
    if start > CONTEXT:
        before = "…" + before.partition(" ")[2]
    if end + CONTEXT < len(page):
        after = after.rpartition(" ")[0] + "…"
    return before, after


def link_to_quote(url: str, quoted: str) -> str:
    """Browsers that know text fragments open the page at the quote and highlight it."""
    words = quoted.split()
    if url.lower().endswith(".pdf") or "#" in url or len(words) < 4:
        return url

    def encode(part: list[str]) -> str:
        return quote(" ".join(part), safe="").replace("-", "%2D")

    text = encode(words) if len(words) < 12 else f"{encode(words[:5])},{encode(words[-5:])}"
    return f"{url}#:~:text={text}"


def brief(result: dict, judgment: dict) -> str:
    """The text behind the "Copy brief" button, for an email or a chat."""
    lines = [
        f"{result['name']}: {VERDICTS[result['verdict']]['word']}",
        judgment.get("what_they_have", ""),
        judgment.get("who_can_license_it", ""),
        judgment.get("recommendation", ""),
        f"Ask them: {judgment['follow_up_question']}" if judgment else "",
        f"{report.app_url()}/company/{result['company_id']}",
    ]
    return "\n".join(line for line in lines if line)


def day(moment) -> str:
    return f"{moment.day} {moment:%B %Y}"


def clock(moment: datetime) -> str:
    return f"{day(moment.astimezone(UTC))}, {moment.astimezone(UTC):%H:%M} UTC"
