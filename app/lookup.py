"""Finds the official website when a row has only a name. When unsure, it says so."""

import asyncio
import html
import re

import httpx
from pydantic import Field

from app import llm
from app.collect import safe_client
from app.evidence import clean_text, mentions, plain_name
from app.safety import SafeProxy
from app.website import domain_of

GUESSED_ENDINGS = (".com", ".ai", ".io")
FOR_SALE = re.compile(
    r"domain (name )?(is |may be )?(for sale|available|parked)|buy this domain|hugedomains|sedo",
    re.IGNORECASE,
)


class Website(llm.Answer):
    domain: str | None = Field(description="Such as acme.com. Null if you are not sure")


SYSTEM = """You name the official website of a company. The name comes from a list of companies \
that may own valuable data. If several companies have this name and none is clearly the best known, \
or if you do not know the company, answer null. A wrong website is much worse than none."""


async def find_website(name: str) -> str | None:
    """An AI and a public list propose websites. Only one that carries the name is accepted."""
    best = await proposed(name)
    async with SafeProxy() as proxy, safe_client(proxy.url) as client:
        for candidates in ([best] if best else [], await suggested(client, name), guessed(name)):
            checked = await asyncio.gather(*(verify(client, name, c) for c in candidates))
            confirmed = {domain for domain in checked if domain}
            if confirmed:
                return confirmed.pop() if len(confirmed) == 1 else None
    return None


async def proposed(name: str) -> str | None:
    try:
        answer, _ = await llm.ask(llm.READERS, SYSTEM, f"Company: {name}", Website)
    except llm.LLMUnavailable:
        return None
    return domain_of(answer.domain or "")


async def suggested(client: httpx.AsyncClient, name: str) -> list[str]:
    try:
        response = await client.get(
            "https://autocomplete.clearbit.com/v1/companies/suggest", params={"query": name}
        )
        response.raise_for_status()
        found = response.json()
        return [c["domain"] for c in found if plain_name(c["name"]) == plain_name(name)][:4]
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return []


def guessed(name: str) -> list[str]:
    word = plain_name(name).replace(" ", "")
    return [word + ending for ending in GUESSED_ENDINGS if domain_of(word + ending)]


async def verify(client: httpx.AsyncClient, name: str, domain: str) -> str | None:
    """Opens the page and checks that its title carries the name. Returns the final domain."""
    try:
        response = await client.get(f"https://{domain}/")
    except httpx.HTTPError:
        return None
    page = response.text[:300_000]
    titles = re.findall(r"<title[^>]*>(.*?)</title>", page, re.IGNORECASE | re.DOTALL)[:1]
    titles += re.findall(r"<meta[^>]+og:(?:site_name|title)[^>]*>", page, re.IGNORECASE)
    title = clean_text(html.unescape(" ".join(titles)))
    if response.status_code != 200 or FOR_SALE.search(page) or not mentions(name, title):
        return None
    return domain_of(str(response.url.copy_with(path="/", query=None)))
