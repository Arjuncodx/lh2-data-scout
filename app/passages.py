"""Finds the few saved paragraphs that fit a question, so that a small AI model can read them."""

import math
import re
from collections import Counter
from dataclasses import dataclass

MAX_PASSAGES = 10
PASSAGE_LENGTH = 700
OTHER_WORDS = (
    "a about an and are can could do does for from has have how is it its me of on that the their "
    "them they this was were what when where which who why will with would you"
)
COMMON = set(OTHER_WORDS.split())


@dataclass
class Source:
    """One piece of text that the AI may quote."""

    label: str
    url: str
    text: str
    ours: bool = False  # Written by us, not by the company.
    note: str = ""  # Which company it is about, for the AI.


def best_passages(question: str, pages: list[dict]) -> list[Source]:
    """The saved paragraphs that share the rarest words with the question."""
    passages = [
        Source(page["kind"], page["url"], part)
        for page in pages
        for part in split_page(page["text"])
    ]
    words = [stems(passage.text) for passage in passages]
    spread = Counter(word for found in words for word in found)
    wanted = {word for word in stems(question) if word in spread}

    def worth(number: int) -> float:
        return sum(math.log(1 + len(passages) / spread[word]) for word in wanted & words[number])

    best = sorted(range(len(passages)), key=worth, reverse=True)[:MAX_PASSAGES]
    return [passages[number] for number in best if worth(number) > 0]


def split_page(text: str) -> list[str]:
    """Lines joined to pieces of a readable size. A long line is cut between two sentences."""
    parts, current = [], ""
    for line in re.split(r"\n|(?<=[.!?]) (?=[A-Z])", text):
        if current and len(current) + len(line) > PASSAGE_LENGTH:
            parts.append(current)
            current = ""
        current = f"{current} {line}".strip()[: PASSAGE_LENGTH * 2]
    return [part for part in [*parts, current] if len(part) > 40]


def stems(text: str) -> set[str]:
    """Words without common ones and without their ending, so "licensing" finds "licence"."""
    return {
        word[:5]
        for word in re.findall(r"[a-z]{2,}", text.lower())
        if word not in COMMON and (len(word) > 2 or word == "ai")
    }
