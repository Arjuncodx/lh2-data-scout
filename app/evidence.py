"""The shared shape of everything we collect, and the clean-up that every text goes through."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

MAX_TEXT = 90_000


@dataclass
class Signal:
    """One saved page, job post or headline, or an honest note that we could not get it."""

    kind: str  # website, privacy, terms, filing, jobs, news, papers or datasets
    url: str
    status: str  # ok, empty, blocked or failed
    text: str = ""
    detail: str = ""
    source: str = ""  # Signals with the same source are not independent of each other.
    published_at: datetime | None = None
    screenshot: bytes | None = None
    id: int = 0


def clean_text(text: str, limit: int | None = MAX_TEXT) -> str:
    """Drops invisible characters, which can hide instructions to an AI, and extra space."""
    text = "".join(
        character
        for character in unicodedata.normalize("NFC", text)
        if character in "\n\t" or unicodedata.category(character) not in ("Cc", "Cf", "Co", "Cs")
    )
    text = re.sub(r"[^\S\n]+", " ", text)
    return re.sub(r" ?\n\s*", "\n", text).strip()[:limit]


def plain_name(name: str) -> str:
    """ "Acme, Inc." and "ACME" become the same text."""
    words = re.findall(r"\w+", name.lower())
    while len(words) > 1 and words[-1] in {
        "inc",
        "llc",
        "ltd",
        "limited",
        "corp",
        "co",
        "gmbh",
        "plc",
    }:
        words.pop()
    return " ".join(words)


def mentions(name: str, text: str) -> bool:
    return bool(plain_name(name)) and f" {plain_name(name)} " in f" {plain_name(text)} "
