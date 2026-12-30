"""Turns a saved result into the short text of one row in the Sheet."""

import os
from datetime import UTC, datetime, timedelta

from app import lh2
from app.score import EXPLORE, PASS, PURSUE, STRENGTH

QUOTES_IN_SHEET = 3
MAX_QUOTE = 220
PRIORITY = "LH2 priority"


def app_url() -> str:
    return os.environ.get("APP_URL") or "https://lh2-data-scout.vercel.app"


def make_cells(result: dict, facts: list[dict]) -> dict[str, str]:
    """Every agent column. An empty text also clears what somebody typed there."""
    cells = dict.fromkeys(
        ("Verdict", "Confidence", "Why", "Evidence", "Follow-up question", "Environment fit"), ""
    )
    cells[PRIORITY] = ""
    cells |= {"Status": status_text(result), "Last checked": "", "Dossier link": ""}
    if result["verdict_id"] is None:
        return cells
    judgment = result["report"]["judgment"] or {}
    cells |= {
        "Verdict": result["verdict"],
        "Confidence": confidence_text(result),
        "Why": why_text(result),
        "Evidence": evidence_text(facts, judgment),
        "Follow-up question": judgment.get("follow_up_question", ""),
        "Last checked": f"{result['checked_at'].astimezone(UTC):%d %b %Y, %H:%M} UTC",
        "Dossier link": f"{app_url()}/company/{result['company_id']}",
    }
    if environment := judgment.get("environment"):
        cells["Environment fit"] = f"{environment['answer'].capitalize()}: {environment['reason']}"
    cells[PRIORITY] = priority_text(result)
    return cells


def priority_text(result: dict) -> str:
    """Such as "HIGH: medical data, similar to LH2's cancer dataset". Older results have no match."""
    match = result["report"].get("lh2")
    if not match:
        return ""
    if result["verdict"] not in (PURSUE, EXPLORE):
        return f"Not used, because the verdict is {result['verdict']}"
    text = f"{match['priority']}: {lh2.FIELDS[match['field']]}"
    if example := match["example"]:
        return f"{text}, similar to {example['name']}"
    return f"{text}, no similar example found"


def confidence_text(result: dict) -> str:
    """The two numbers mean different things, so each one says what it measures."""
    measured = "blocker proof" if result["verdict"] == PASS else "public proof"
    return f"{result['score']:.0%} ({measured})"


def status_text(result: dict) -> str:
    match result["status"]:
        case "running":
            return "Researching"
        case "queued":
            return "Waiting for the AI limit" if "limit" in result["problem"] else "Queued"
        case "failed":
            return f"Failed: {result['problem']}"
        case "done" if result["domain"] is None:
            return "NEEDS WEBSITE"
    return result["note"] or "Done"


def why_text(result: dict) -> str:
    judgment = result["report"]["judgment"]
    if not judgment:
        return "We found no verified facts, so the agent does not guess."
    sentences = [
        judgment["what_they_have"],
        judgment["who_can_license_it"],
        judgment["recommendation"],
        f"AI training by others: {judgment['ai_training']['answer']}.",
    ]
    if corrected := result["report"]["corrected"]:
        sentences.append(f"(Code changed the verdict: {corrected}.)")
    if unconfirmed := result["report"].get("unconfirmed"):
        sentences.append(f"(No quote confirms this number: {', '.join(unconfirmed)}.)")
    return " ".join(sentences)


def evidence_text(facts: list[dict], judgment: dict) -> str:
    """The strongest quotes that the judge used, each with its link."""
    cited = [number for reason in judgment.get("reasons", []) for number in reason["facts"]]
    used = [fact for fact in facts if fact["number"] in cited and not fact["struck"]]
    used.sort(key=lambda fact: (-STRENGTH[fact["strength"]], cited.index(fact["number"])))
    lines = []
    for fact in used[:QUOTES_IN_SHEET]:
        quote = fact["quote"].replace("\n", " ")
        if len(quote) > MAX_QUOTE:
            quote = quote[:MAX_QUOTE].rsplit(" ", 1)[0] + "…"
        lines.append(f"“{quote}” {fact['url']}")
    return "\n".join(lines)


def history_row(run: dict) -> list[str]:
    """One line of the Run_History tab: the columns are named in apps_script/Code.gs."""
    finished = clock(run["finished_at"]) if run["finished_at"] else "stopped halfway"
    if run["unfinished"] or (not run["finished_at"] and is_recent(run["started_at"])):
        finished = "still working"
    return [
        str(run["id"]),
        run["started_by"],
        clock(run["started_at"]),
        finished,
        *(str(run[name]) for name in ("sheet_rows", "queued", "done", "failed")),
        run["problem"] or (f"{run['put_back']} put back in the queue" if run["put_back"] else ""),
    ]


def is_recent(moment: datetime) -> bool:
    return datetime.now(UTC) - moment < timedelta(minutes=10)


def clock(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%d %b %Y, %H:%M:%S} UTC"
