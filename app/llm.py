"""Asks Gemini, Groq or OpenRouter for an answer in a fixed shape, and moves to the next model on trouble."""

import asyncio
import json
import os
from collections.abc import Callable

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

# Every model has a free daily limit of its own: about 500 calls for a reader, 20 for a judge.
# The last two readers are spare: they help only on a day when both small models are used up.
READERS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-3.5-flash",
]
JUDGES = [
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
]
CHALLENGERS = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
# For visitors of the website. Two companies in turn, so that the limit of one does not stop it.
TALKERS = [CHALLENGERS[0], *READERS[:2], *CHALLENGERS[1:]]
# A free model of OpenRouter with only 50 calls a day, so it is the last resort. The other free one
# that we tried invented many quotes, so it is not used.
SPARE = ["z-ai/glm-5.3:free"]
SPARE_TIMEOUT_SECONDS = 150
ROUNDS = 3
ONE_MINUTE = 65  # A limit that lasts longer than this means: use another model instead.
ONE_DAY = 86_400
TIMEOUT_SECONDS = 60
THINK = {True: "high", False: "low"}


class Answer(BaseModel):
    """Base for every answer. Unknown fields are refused, so a bad answer is noticed."""

    model_config = ConfigDict(extra="forbid")


class LLMUnavailable(Exception):
    """No model could answer. The saved signals stay, and the job waits for the next run."""

    def __init__(self, problem: str, seconds: float = 0):
        super().__init__(problem)
        self.seconds = seconds  # Until the first model has free calls again, if it told us.


class Limited(Exception):
    def __init__(self, seconds: float):
        super().__init__("limit reached")
        self.seconds = seconds


def judge_models() -> list[str]:
    # Development sets JUDGE_MODEL to the fast model, to save the small daily limits.
    if chosen := os.environ.get("JUDGE_MODEL"):
        return [chosen, *READERS]
    return [*JUDGES, CHALLENGERS[0], *READERS]


def challengers_for(judge: str) -> list[str]:
    """Models of another company first, because they make other mistakes."""
    others = [*CHALLENGERS, *READERS]
    return sorted((m for m in others if m != judge), key=lambda m: ("/" in m) == ("/" in judge))


async def ask[T: Answer](
    models: list[str],
    system: str,
    prompt: str,
    shape: type[T],
    think: bool | str = False,
    once: bool = False,
) -> tuple[T, str]:
    """Returns the answer and the name of the model that gave it.

    A busy model is left at once for the next one. If all of them fail, those that are only busy
    for a moment are asked again. With `once` nobody waits: each model is tried one time.
    """
    problems: list[str] = []
    limits: list[float] = []
    spare = SPARE if os.environ.get("OPENROUTER_API_KEY") and not once else []
    models = list(dict.fromkeys([*models, *spare]))
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        for round_number in range(ROUNDS):
            busy: dict[str, float] = {}
            for model in models:
                call = service_of(model)
                for _ in range(2):
                    try:
                        text = await call(client, model, system, prompt, shape, think)
                        return shape.model_validate_json(text), model
                    except Limited as limit:
                        problems.append(f"{model}: limit reached")
                        busy[model] = limit.seconds
                        limits.append(limit.seconds)
                        break
                    except httpx.TimeoutException:
                        problems.append(f"{model}: no answer in time")
                        break  # Waiting twice would eat the time of the other models.
                    except httpx.HTTPStatusError as error:
                        problems.append(f"{model}: HTTP {error.response.status_code}")
                        if error.response.status_code >= 500:
                            busy[model] = 12.0 * (round_number + 1)
                        break
                    except (httpx.HTTPError, ValidationError, LookupError, ValueError) as error:
                        problems.append(f"{model}: {type(error).__name__}")
                        await asyncio.sleep(1)
            models = [model for model in models if busy.get(model, ONE_DAY) <= ONE_MINUTE]
            if once or not models or round_number == ROUNDS - 1:
                break
            await asyncio.sleep(min(busy[model] for model in models))
    raise LLMUnavailable("; ".join(problems), min(limits, default=0))


def service_of(model: str) -> Callable:
    if model.endswith(":free"):
        return call_openrouter
    return call_groq if "/" in model else call_gemini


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
                "thinkingConfig": {"thinkingLevel": THINK.get(think, think)},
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


async def call_openrouter(client, model, system, prompt, shape, think) -> str:
    response = await client.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"},
        timeout=SPARE_TIMEOUT_SECONDS,
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "reasoning": {"effort": "low"},
            "provider": {"require_parameters": True},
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
