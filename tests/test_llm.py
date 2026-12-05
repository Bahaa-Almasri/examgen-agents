"""LLM factory, rate limiter and retry behavior (no network)."""

from typing import Literal

import pytest
from pydantic import BaseModel, Field, SecretStr

from examgen.config import Settings
from examgen.llm import (
    AGENT_TEMPERATURES,
    ChatModelFactory,
    LLMConfigError,
    LLMUnavailableError,
    embeddings_id,
    get_rate_limiter,
    invoke_with_retry,
    is_daily_quota,
    is_transient,
    make_chat_model,
    relaxed_json_schema,
    structured_output_kwargs,
    structured_schema,
    suggested_delay,
)


def settings(**overrides) -> Settings:
    base = {"llm_model": "gemini-test", "google_api_key": SecretStr("dummy-key")}
    return Settings(_env_file=None, **{**base, **overrides})


def test_missing_model_or_key_is_a_clear_config_error():
    with pytest.raises(LLMConfigError, match="LLM_MODEL"):
        make_chat_model(settings(llm_model=""), 0)
    with pytest.raises(LLMConfigError, match="GOOGLE_API_KEY"):
        make_chat_model(settings(google_api_key=None), 0)


def test_gemini_model_is_built_from_settings_without_network():
    model = make_chat_model(settings(llm_max_rpm=6), 0.3)
    assert type(model).__name__ == "ChatGoogleGenerativeAI"
    assert model.model.endswith("gemini-test") and model.temperature == 0.3
    assert model.rate_limiter is get_rate_limiter(6)
    assert structured_output_kwargs(settings()) == {"method": "json_schema"}


class _Slot(BaseModel):
    kind: Literal["a", "b"]
    maximum: float = Field(gt=0, le=100)                 # a field that shares a keyword's name


class _Plan(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    slots: list[_Slot] = Field(min_length=1, max_length=15)


def test_gemini_gets_the_schema_without_decoder_bounds():
    def keywords(node, names=False) -> set[str]:
        if isinstance(node, list):
            return set().union(*map(keywords, node)) if node else set()
        if not isinstance(node, dict):
            return set()
        here = set() if names else set(node)
        return here.union(*(keywords(v, names=not names and k in ("properties", "$defs")) for k, v in node.items()))

    bounds = {"exclusiveMinimum", "maximum", "minItems", "maxItems", "minLength", "maxLength"}
    assert bounds <= keywords(_Plan.model_json_schema())
    relaxed = relaxed_json_schema(_Plan)
    assert not bounds & keywords(relaxed)
    slot = relaxed["$defs"]["_Slot"]
    assert set(slot["properties"]) == {"kind", "maximum"} and slot["required"] == ["kind", "maximum"]
    assert slot["properties"]["kind"]["enum"] == ["a", "b"] and slot["properties"]["maximum"]["type"] == "number"
    assert relaxed["properties"]["slots"]["items"] == {"$ref": "#/$defs/_Slot"} and relaxed["title"] == "_Plan"
    assert structured_schema(settings(), _Plan) == relaxed
    assert structured_schema(settings(llm_provider="openai"), _Plan) is _Plan


def test_factory_uses_role_temperatures_and_caches():
    factory = ChatModelFactory(settings())
    assert factory("author").temperature == AGENT_TEMPERATURES["author"] == 0.7
    assert factory("analyst").temperature == 0.0
    assert factory("author") is factory("author")


class Coded(Exception):
    def __init__(self, code: int, text: str = "") -> None:
        super().__init__(text or f"error {code}")
        self.code = code


@pytest.mark.parametrize("exc,transient", [
    (Coded(429), True), (Coded(503), True), (Coded(500), True), (Coded(400), False), (Coded(404), False),
    (RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded"), True),
    (RuntimeError("503 UNAVAILABLE: the model is overloaded"), True),
    (TimeoutError(), True), (ConnectionError(), True),
    (ValueError("Invalid argument: schema"), False),
])
def test_transient_errors_are_recognized(exc, transient):
    assert is_transient(exc) is transient


def test_daily_quota_and_suggested_delay_are_read_from_the_error():
    daily = RuntimeError("429 RESOURCE_EXHAUSTED. quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    minute = RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 37.5s. 'retryDelay': '37s'")
    assert is_daily_quota(daily) and not is_daily_quota(minute)
    assert suggested_delay(minute) == 37.5
    assert suggested_delay(ValueError("nope")) is None


class Flaky:
    """Fails with the given exceptions, then returns 'ok'."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.calls = 0

    def invoke(self, value):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def test_retry_backs_off_then_succeeds():
    sleeps: list[float] = []
    flaky = Flaky(Coded(429), Coded(503))
    assert invoke_with_retry(flaky, "x", sleep=sleeps.append, base_delay=2) == "ok"
    assert flaky.calls == 3 and len(sleeps) == 2
    assert 1 <= sleeps[0] <= 2 and 2 <= sleeps[1] <= 4         # exponential with jitter


def test_retry_honors_the_server_delay():
    sleeps: list[float] = []
    invoke_with_retry(Flaky(RuntimeError("429 quota, retry in 20s")), "x", sleep=sleeps.append)
    assert sleeps == [20.0]


def test_non_transient_errors_are_not_retried():
    flaky = Flaky(ValueError("bad schema"))
    with pytest.raises(ValueError):
        invoke_with_retry(flaky, "x", sleep=lambda s: None)
    assert flaky.calls == 1


def test_persistent_or_daily_rate_limits_become_a_safe_error():
    with pytest.raises(LLMUnavailableError, match="unavailable"):
        invoke_with_retry(Flaky(*[Coded(429)] * 5), "x", attempts=3, sleep=lambda s: None)
    flaky = Flaky(RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDay"))
    with pytest.raises(LLMUnavailableError, match="daily"):
        invoke_with_retry(flaky, "x", sleep=lambda s: None)
    assert flaky.calls == 1


def test_embeddings_id_names_the_vector_space():
    assert embeddings_id(settings()) == "fastembed:BAAI/bge-small-en-v1.5"
    assert embeddings_id(settings(embeddings_provider="google")) == "google:gemini-embedding-001"
