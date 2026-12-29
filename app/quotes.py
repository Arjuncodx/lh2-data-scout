"""Checks that a quote really stands on the saved page. The page's own wording is what we keep."""

import re
import unicodedata

from rapidfuzz import fuzz

SAME = str.maketrans(
    {
        **dict.fromkeys("‘’‚‛′`´", "'"),
        **dict.fromkeys("“”„‟″«»", '"'),
        **dict.fromkeys("‐‑‒–—―−", "-"),
    }
)
MIN_LENGTH = 20
MIN_FUZZY_LENGTH = 25
MIN_SCORE = 92
END_WORDS = 5
MAX_MISSING = 260
NEGATIVE = re.compile(
    r"\b(?:no|not|never|none|nor|neither|without|cannot|except|unless|prohibit\w*|\w+n't)\b"
)


def find_quote(quote: str, page: str, exact_only: bool) -> str | None:
    """Returns the matching text from the page, or None if the page does not say this."""
    wanted, _ = even_out(quote.strip(" \"'“”‘’."))
    text, positions = even_out(page)
    if len(wanted) < MIN_LENGTH:
        return None
    start = text.find(wanted)
    end = start + len(wanted)
    if start < 0:
        start, end = with_missing_middle(wanted, text)
    if start < 0:
        # In legal text one changed word can reverse the meaning, so it must match exactly.
        if exact_only or len(wanted) < MIN_FUZZY_LENGTH:
            return None
        near = fuzz.partial_ratio_alignment(wanted, text, score_cutoff=MIN_SCORE)
        if near is None or not near.dest_end:
            return None
        start, end = whole_words(text, near.dest_start, near.dest_end)
        if key_words(wanted) != key_words(text[start:end]):
            return None
    return page[positions[start] : positions[end - 1] + 1].strip()


def even_out(text: str) -> tuple[str, list[int]]:
    """Same quote marks, dashes, spaces and letter size. Also returns where each letter was."""
    letters, positions = [], []
    for position, original in enumerate(text.translate(SAME)):
        if unicodedata.category(original) == "Cf":
            continue  # Soft hyphens and other invisible characters.
        # PDF files often store "fi" as one special letter. This makes it two normal ones.
        for letter in unicodedata.normalize("NFKC", original).lower():
            if letter.isspace():
                if not letters or letters[-1] == " ":
                    continue
                letter = " "
            letters.append(letter)
            positions.append(position)
    return "".join(letters), positions


def with_missing_middle(wanted: str, text: str) -> tuple[int, int]:
    """Finds a quote from which the model left out words in the middle, such as brackets.

    We keep the full text of the page, and never accept it if a number or a "not" was left out.
    """
    words = wanted.split()
    if len(words) >= 2 * END_WORDS:
        first, last = " ".join(words[:END_WORDS]), " ".join(words[-END_WORDS:])
        start = text.find(first)
        end = text.find(last, start + len(first), start + len(wanted) + MAX_MISSING)
        if start >= 0 and end >= 0:
            end += len(last)
            if key_words(wanted) == key_words(text[start:end]):
                return start, end
    return -1, -1


def whole_words(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1].isalnum() and text[start].isalnum():
        start -= 1
    while end < len(text) and text[end - 1].isalnum() and text[end].isalnum():
        end += 1
    return start, end


def key_words(text: str) -> tuple[list[str], list[str]]:
    """Numbers and negative words must be the same in a near match."""
    return re.findall(r"\d+(?:[.,]\d+)*", text), NEGATIVE.findall(text)
