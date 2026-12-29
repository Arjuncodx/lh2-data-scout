"""Asks Gemini or Groq for an answer in a fixed shape, and moves to the next model on trouble."""

import asyncio
import json
import os

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

FAST = "gemini-3.5-flash-lite"
READERS = [FAST, "gemini-3.1-flash-lite"]  # For planning and extraction; the second is a backup.
CHALLENGER = "openai/gpt-oss-120b"
LONGEST_WAIT = 20  # A limit that lasts longer than this means: use the next model instead.
ONE_MINUTE = 65  # If every model is at its limit, a limit per minute is still worth waiting for.
TIMEOUT_SECONDS = 60


class Answer(BaseModel):
    """Base for every answer. Unknown fields are refused, so a bad answer is noticed."""

    model_config = ConfigDict(extra="forbid")


class LLMUnavailable(Exception):
    """No model could answer. The saved signals stay, and the job waits for the next run."""


class Limited(Exception):
    def __init__(self, seconds: float):
        super().__init__("limit reached")
        self.seconds = seconds


def judge_models() -> list[str]:
    # Development sets JUDGE_MODEL to the fast model, to save the small daily limit.
    return list(
        dict.fromkeys([os.environ.get("JUDGE_MODEL") or "gemini-3.8-flash", CHALLENGER, FAST])
    )


async def ask[T: Answer](
    models: list[str], system: str, prompt: str, shape: type[T], think: bool = False
) -> tuple[T, str]:
    """Returns the answer and the name of the model that gave it."""
    problems: list[str] = []
    waits: dict[str, float] = {}
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        answer = await try_all(client, models, system, prompt, shape, think, problems, waits)
        if answer is None and waits and min(waits.values()) <= ONE_MINUTE:
            # Only a limit per minute is in the way, so waiting is cheaper than starting again.
            model = min(waits, key=waits.get)
            await asyncio.sleep(waits[model])
            answer = await try_all(client, [model], system, prompt, shape, think, problems, {})
    if answer is None:
        raise LLMUnavailable("; ".join(problems))
    return answer


async def try_all(client, models, system, prompt, shape, think, problems, waits):
    for model in models:
        call = call_groq if "/" in model else call_gemini
        for _ in range(2):
            wait = 2.0
            try:
                return shape.model_validate_json(
                    await call(client, model, system, prompt, shape, think)
                ), model
            except Limited as limit:
                problems.append(f"{model}: limit reached")
                waits[model] = limit.seconds
                if limit.seconds > LONGEST_WAIT:
                    break
                wait = limit.seconds
            except httpx.TimeoutException:
                problems.append(f"{model}: no answer in {TIMEOUT_SECONDS} seconds")
                break  # Waiting twice would eat the time of the other models.
            except (httpx.HTTPError, ValidationError, LookupError, ValueError) as error:
                status = getattr(getattr(error, "response", None), "status_code", "")
                problems.append(f"{model}: {type(error).__name__} {status}".strip())
            await asyncio.sleep(wait)
    return None


async def call_gemini(client, model, system, prompt, shape, think) -> str:
    response = await client.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": flat_schema(shape),
                "thinkingConfig": {"thinkingLevel": "high" if think else "low"},
            },
        },
    )
    check_limit(response)
    parts = response.json()["candidates"][0]["content"]["parts"]
    return "".join(part.get("text", "") for part in parts if not part.get("thought"))


async def call_groq(client, model, system, prompt, shape, think) -> str:
    response = await client.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "reasoning_effort": "medium" if think else "low",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": flat_schema(shape)},
            },
        },
    )
    check_limit(response)
    return response.json()["choices"][0]["message"]["content"]


def check_limit(response: httpx.Response) -> None:
    if response.status_code == 429:
        raise Limited(retry_seconds(response))
    if response.status_code == 413:  # Groq: this prompt can never fit in the limit.
        raise Limited(float("inf"))
    response.raise_for_status()


def retry_seconds(response: httpx.Response) -> float:
    """How long the service asks us to wait. Unknown means too long, so we change model."""
    try:
        if "retry-after" in response.headers:
            return float(response.headers["retry-after"])
        for detail in response.json()["error"].get("details", []):
            if "retryDelay" in detail:
                return float(detail["retryDelay"].rstrip("s"))
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return float("inf")


def flat_schema(shape: type[BaseModel]) -> dict:
    """The JSON schema without references or defaults, which both services accept."""
    schema = shape.model_json_schema()
    definitions = schema.pop("$defs", {})

    def flatten(node):
        if isinstance(node, list):
            return [flatten(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return flatten(definitions[node["$ref"].split("/")[-1]])
        return {
            key: {name: flatten(value) for name, value in part.items()}
            if key == "properties"
            else flatten(part)
            for key, part in node.items()
            if key not in ("title", "default")
        }

    return json.loads(json.dumps(flatten(schema)))
