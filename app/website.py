"""Turns whatever was typed in the Website column into one clean domain."""

import ipaddress
import re
from urllib.parse import urlsplit

LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
INTERNAL_ENDINGS = {"localhost", "local", "internal", "lan", "home", "corp", "test", "invalid"}
# A page on one of these describes a company; it is not the company's own website.
PROFILE_SITES = {
    "crunchbase.com", "facebook.com", "github.com", "glassdoor.com", "google.com",
    "instagram.com", "linkedin.com", "pitchbook.com", "tiktok.com", "twitter.com",
    "wikipedia.org", "x.com", "ycombinator.com", "youtube.com",
}  # fmt: skip


def domain_of(text: str) -> str | None:
    """Returns "acme.com" for "https://www.Acme.com/about", or None if it is not a website."""
    text = text.strip()
    if not text or any(character.isspace() for character in text):
        return None
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        host = (parts.hostname or "").rstrip(".").encode("idna").decode()
    except ValueError:
        return None
    host = host.lower().removeprefix("www.")
    if parts.scheme not in ("http", "https") or parts.username or not is_public_name(host):
        return None
    is_profile = any(host == site or host.endswith(f".{site}") for site in PROFILE_SITES)
    return None if is_profile and parts.path.strip("/") else host


def is_public_name(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    labels = host.split(".")
    return (
        len(labels) > 1
        and len(host) <= 253
        and all(LABEL.fullmatch(label) for label in labels)
        and not labels[-1].isdigit()
        and labels[-1] not in INTERNAL_ENDINGS
    )
