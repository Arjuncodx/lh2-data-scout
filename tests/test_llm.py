import httpx
import pytest
from pydantic import BaseModel

from app import llm


class Inner(llm.Answer):
    number: int | None = None


class Shape(llm.Answer):
    inner: list[Inner]


GOOD = '{"inner": [{"number": 1}]}'


@pytest.fixture
def models(monkeypatch):
    """Each model gives its prepared answers in order. No real AI is called."""
    script: dict[str, list] = {}
    called: list[str] = []

    async def call(client, model, *_):
        called.append(model)
        answer = script[model].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def no_wait(_):
        pass

    monkeypatch.setattr(llm, "call_gemini", call)
    monkeypatch.setattr(llm, "call_groq", call)
    monkeypatch.setattr(llm, "call_openrouter", call)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(llm.asyncio, "sleep", no_wait)
    return script, called


async def test_a_daily_limit_moves_straight_to_the_next_model(models):
    script, called = models
    script |= {"gemini-x": [llm.Limited(3600)], "openai/x": [GOOD]}
    answer, model = await llm.ask(["gemini-x", "openai/x"], "", "", Shape)
    assert (model, called) == ("openai/x", ["gemini-x", "openai/x"])
    assert answer.inner[0].number == 1


async def test_a_short_limit_and_a_bad_answer_are_tried_once_more(models):
    script, called = models
    script |= {"gemini-x": [llm.Limited(5), GOOD], "gemini-y": ['{"wrong": 1}', GOOD]}
    assert (await llm.ask(["gemini-x"], "", "", Shape))[1] == "gemini-x"
    assert (await llm.ask(["gemini-y"], "", "", Shape))[1] == "gemini-y"
    assert called == ["gemini-x"] * 2 + ["gemini-y"] * 2


async def test_when_every_model_fails_the_error_says_so_without_secrets(models):
    script, _ = models
    script |= {"gemini-x": [httpx.ConnectError("key=SECRET")] * 2}
    with pytest.raises(llm.LLMUnavailable, match="gemini-x: ConnectError") as error:
        await llm.ask(["gemini-x"], "", "", Shape)
    assert "SECRET" not in str(error.value)


@pytest.mark.parametrize(
    ("response", "seconds"),
    [
        (httpx.Response(429, headers={"retry-after": "7"}), 7),
        (httpx.Response(429, json={"error": {"details": [{"retryDelay": "12s"}]}}), 12),
        (httpx.Response(429, json={"error": {}}), float("inf")),
        (httpx.Response(429, text="busy"), float("inf")),
        (httpx.Response(413), float("inf")),
    ],
)
def test_the_wait_comes_from_the_service(response, seconds):
    with pytest.raises(llm.Limited) as limit:
        llm.check_limit(response)
    assert limit.value.seconds == seconds


def test_the_schema_has_no_references_and_forbids_extra_fields():
    class Outer(BaseModel):
        title: Shape

    schema = llm.flat_schema(Outer)
    assert "$" not in str(schema) and "default" not in str(schema)
    assert "title" in schema["properties"]  # A field may be called "title".
    assert schema["properties"]["title"]["additionalProperties"] is False


async def test_a_slow_model_is_not_asked_twice(models):
    script, called = models
    script |= {"gemini-x": [httpx.ReadTimeout("")], "gemini-y": [GOOD]}
    assert (await llm.ask(["gemini-x", "gemini-y"], "", "", Shape))[1] == "gemini-y"
    assert called == ["gemini-x", "gemini-y"]


async def test_if_only_a_limit_per_minute_is_left_it_waits_once_more(models):
    script, called = models
    script |= {"gemini-x": [llm.Limited(45), GOOD], "gemini-y": [llm.Limited(40_000)]}
    assert (await llm.ask(["gemini-x", "gemini-y"], "", "", Shape))[1] == "gemini-x"
    assert called == ["gemini-x", "gemini-y", "gemini-x"]


async def test_an_overloaded_model_is_asked_again_after_the_others(models):
    script, called = models
    overloaded = httpx.HTTPStatusError("", request=None, response=httpx.Response(503))
    script |= {"gemini-x": [overloaded, overloaded, GOOD], "gemini-y": [llm.Limited(40_000)]}
    assert (await llm.ask(["gemini-x", "gemini-y"], "", "", Shape))[1] == "gemini-x"
    assert called == ["gemini-x", "gemini-y", "gemini-x", "gemini-x"]


def test_the_challenger_comes_from_another_company_first(monkeypatch):
    monkeypatch.delenv("JUDGE_MODEL", raising=False)
    assert "/" in llm.challengers_for("gemini-3.8-flash")[0]
    others = llm.challengers_for("openai/gpt-oss-120b")
    assert "/" not in others[0] and "openai/gpt-oss-120b" not in others


async def test_the_spare_models_are_asked_last_and_only_with_a_key(models, monkeypatch):
    script, called = models
    script |= {"gemini-x": [llm.Limited(40_000)] * 2, llm.SPARE[0]: [GOOD]}
    with pytest.raises(llm.LLMUnavailable):
        await llm.ask(["gemini-x"], "", "", Shape)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    assert (await llm.ask(["gemini-x"], "", "", Shape))[1] == llm.SPARE[0]
    assert called == ["gemini-x", "gemini-x", llm.SPARE[0]]
