"""Chat model and embeddings factories, the shared rate limiter, and retries for transient LLM errors.

Changing the model or provider is a ``.env`` edit (``LLM_PROVIDER``, ``LLM_MODEL``), never a code change.
Free tiers allow only a few requests per minute, so every chat model shares one client-side rate limiter
(``LLM_MAX_RPM``) and every call goes through ``invoke_with_retry``, which backs off on 429 and 5xx errors.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from typing import Any, Literal

from langchain.chat_models import init_chat_model
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import BaseModel

from examgen.config import Settings

log = logging.getLogger(__name__)

Role = Literal["analyst", "planner", "author", "reviewer"]

#: Sampling temperature per agent: deterministic gatekeeping and review, some variety when writing.
AGENT_TEMPERATURES: dict[Role, float] = {"analyst": 0.0, "planner": 0.3, "author": 0.7, "reviewer": 0.0}

REQUEST_TIMEOUT_SECONDS = 120
GOOGLE_EMBEDDINGS_DEFAULT = "gemini-embedding-001"


class LLMConfigError(RuntimeError):
    """The LLM is not configured (missing model id or API key). The message is safe to show."""


class LLMUnavailableError(RuntimeError):
    """The LLM kept failing with transient errors (rate limits, outages). The message is safe to show."""


# --------------------------------------------------------------------------------------------------
# Chat models
# --------------------------------------------------------------------------------------------------

_limiters: dict[int, InMemoryRateLimiter] = {}
_limiters_lock = threading.Lock()


def get_rate_limiter(max_rpm: int) -> InMemoryRateLimiter:
    """One process-wide limiter per RPM value: the quota belongs to the API key, not to an agent."""
    with _limiters_lock:
        if max_rpm not in _limiters:
            _limiters[max_rpm] = InMemoryRateLimiter(
                requests_per_second=max_rpm / 60, check_every_n_seconds=0.1, max_bucket_size=1)
        return _limiters[max_rpm]


def make_chat_model(settings: Settings, temperature: float) -> BaseChatModel:
    """A chat model from settings. Raises LLMConfigError when the model or key is missing."""
    if not settings.llm_model:
        raise LLMConfigError("LLM_MODEL is not set. Put a model id in .env (see README).")
    kwargs: dict[str, Any] = {}
    if settings.llm_provider == "google_genai":
        if settings.google_api_key is None or not settings.google_api_key.get_secret_value():
            raise LLMConfigError("GOOGLE_API_KEY is not set. Put your Gemini API key in .env (see README).")
        kwargs.update(google_api_key=settings.google_api_key.get_secret_value(),
                      max_retries=1,  # backoff is handled by invoke_with_retry
                      timeout=REQUEST_TIMEOUT_SECONDS)
    return init_chat_model(model=settings.llm_model, model_provider=settings.llm_provider,
                           temperature=temperature, rate_limiter=get_rate_limiter(settings.llm_max_rpm), **kwargs)


def structured_output_kwargs(settings: Settings) -> dict[str, Any]:
    """Extra arguments for ``with_structured_output``: Gemini uses its native JSON-schema mode."""
    return {"method": "json_schema"} if settings.llm_provider == "google_genai" else {}


#: JSON-schema bounds Gemini compiles into its decoder. Nested ones (a bounded list of bounded lists of bounded
#: numbers) make it reject the schema with "too many states for serving".
_DECODER_BOUNDS = frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minItems", "maxItems",
                             "minLength", "maxLength", "pattern", "format"})


def relaxed_json_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """``schema``'s JSON schema without numeric, length and item-count bounds.

    The model is still asked for the same shape, types and enums; the bounds are enforced afterwards, when the
    reply is validated against ``schema`` (and repaired once if it breaks one).
    """
    def strip(node: Any, *, names: bool = False) -> Any:
        if isinstance(node, list):
            return [strip(item) for item in node]
        if not isinstance(node, dict):
            return node
        if names:                                   # a properties / $defs map: its keys are names, not keywords
            return {key: strip(value) for key, value in node.items()}
        return {key: strip(value, names=key in ("properties", "$defs"))
                for key, value in node.items() if key not in _DECODER_BOUNDS}

    return strip(schema.model_json_schema())


def structured_schema(settings: Settings, schema: type[BaseModel]) -> type[BaseModel] | dict[str, Any]:
    """The schema to hand ``with_structured_output``: relaxed for Gemini, the model itself otherwise."""
    return relaxed_json_schema(schema) if settings.llm_provider == "google_genai" else schema


class ChatModelFactory:
    """Chat models per agent role, created on first use and cached."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._models: dict[Role, BaseChatModel] = {}
        self._lock = threading.Lock()

    def __call__(self, role: Role) -> BaseChatModel:
        with self._lock:
            if role not in self._models:
                self._models[role] = make_chat_model(self.settings, AGENT_TEMPERATURES[role])
            return self._models[role]


# --------------------------------------------------------------------------------------------------
# Retries
# --------------------------------------------------------------------------------------------------

_TRANSIENT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "rate limit", "quota", "500", "502", "503", "504",
                      "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED", "overloaded", "timed out", "timeout",
                      "disconnected", "connection reset", "connection aborted")
# Transport errors of the HTTP clients the model SDKs use (httpx, httpcore and their forks, aiohttp, requests,
# urllib3), matched by class name so the check does not depend on which client is installed. A connection
# the server dropped is worth retrying; a malformed request built on our side is not.
_NETWORK_ERRORS = frozenset({"TransportError", "NetworkError", "TimeoutException", "ConnectError", "ReadError",
                             "WriteError", "CloseError", "RemoteProtocolError", "ServerDisconnectedError",
                             "ClientConnectionError", "ChunkedEncodingError", "ProtocolError", "IncompleteRead"})
_NOT_NETWORK_ERRORS = frozenset({"LocalProtocolError", "UnsupportedProtocol", "InvalidURL"})
_NETWORK_MODULES = ("httpx", "httpcore", "aiohttp", "requests", "urllib3", "h11", "h2")
_DAILY_QUOTA_MARKERS = ("PerDay", "per day", "per_day", "daily")
_RETRY_DELAY = re.compile(r"retry(?:Delay|_delay| in)?\W{0,12}(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def _is_network_error(exc: BaseException) -> bool:
    if type(exc).__name__ in _NOT_NETWORK_ERRORS:
        return False
    return any(cls.__name__ in _NETWORK_ERRORS and cls.__module__.startswith(_NETWORK_MODULES)
               for cls in type(exc).__mro__)


def _causes(exc: BaseException, limit: int = 5) -> list[BaseException]:
    """``exc`` and the exceptions it was explicitly raised from (SDKs often wrap the transport error)."""
    chain: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and current not in chain and len(chain) < limit:
        chain.append(current)
        current = current.__cause__
    return chain


def is_transient(exc: BaseException) -> bool:
    """True for errors worth retrying: rate limits, server errors, timeouts, dropped connections."""
    if any(isinstance(e, (TimeoutError, ConnectionError)) or _is_network_error(e) for e in _causes(exc)):
        return True
    code = _status_code(exc)
    if code is not None:
        return code == 429 or 500 <= code < 600
    text = f"{type(exc).__name__}: {exc}"
    return any(marker.lower() in text.lower() for marker in _TRANSIENT_MARKERS)


def is_daily_quota(exc: BaseException) -> bool:
    """True when a rate-limit error is about the daily quota: waiting minutes will not help."""
    text = str(exc)
    return is_transient(exc) and any(marker.lower() in text.lower() for marker in _DAILY_QUOTA_MARKERS)


def suggested_delay(exc: BaseException) -> float | None:
    """The server's suggested wait ("retry in 37s", "retryDelay": "37s"), if it gave one."""
    match = _RETRY_DELAY.search(str(exc))
    return float(match.group(1)) if match else None


def invoke_with_retry(runnable: Any, value: Any, *, attempts: int = 4, base_delay: float = 2.0,
                      max_delay: float = 60.0, sleep: Callable[[float], None] = time.sleep) -> Any:
    """``runnable.invoke(value)`` with exponential backoff and jitter on transient errors.

    Non-transient errors propagate unchanged. When transient errors persist, or the daily quota is used
    up, raises LLMUnavailableError with a message that is safe to show to callers.
    """
    for attempt in range(1, attempts + 1):
        try:
            return runnable.invoke(value)
        except Exception as exc:
            if not is_transient(exc):
                raise
            if is_daily_quota(exc):
                raise LLMUnavailableError(
                    "The language model's daily free-tier quota is used up. Try again tomorrow or use "
                    "another API key.") from exc
            if attempt == attempts:
                raise LLMUnavailableError(
                    "The language model is unavailable (rate limit or outage). Try again later.") from exc
            delay = min(max_delay, base_delay * 2 ** (attempt - 1)) * (0.5 + random.random() / 2)
            delay = min(max_delay, max(delay, suggested_delay(exc) or 0.0))
            log.warning("Transient LLM error (attempt %d/%d), retrying in %.1fs: %s",
                        attempt, attempts, delay, type(exc).__name__)
            sleep(delay)
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------------------------------
# Embeddings
# --------------------------------------------------------------------------------------------------


def embeddings_model_name(settings: Settings) -> str:
    """The embedding model actually used for the configured provider."""
    if settings.embeddings_provider == "google" and settings.embeddings_model.startswith("BAAI/"):
        return GOOGLE_EMBEDDINGS_DEFAULT
    return settings.embeddings_model


def embeddings_id(settings: Settings) -> str:
    """Identifies the embedding space (stored with the index; a different id means re-index)."""
    return f"{settings.embeddings_provider}:{embeddings_model_name(settings)}"


def make_embeddings(settings: Settings) -> Embeddings:
    """The configured embedding model, cached per process. FastEmbed models download to DATA_DIR/models."""
    api_key = settings.google_api_key.get_secret_value() if settings.google_api_key else None
    return _embeddings(settings.embeddings_provider, embeddings_model_name(settings), str(settings.models_dir),
                       api_key)


class FastEmbedEmbeddings(Embeddings):
    """A local FastEmbed (ONNX) model behind LangChain's ``Embeddings`` interface.

    Same calls and settings as the former ``langchain_community`` wrapper (max length 512, batches of 256),
    so the vectors, and any index built with them, stay the same.
    """

    MAX_LENGTH = 512
    BATCH_SIZE = 256

    def __init__(self, model_name: str, cache_dir: str | None = None) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name, max_length=self.MAX_LENGTH, cache_dir=cache_dir)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.embed(list(texts), batch_size=self.BATCH_SIZE)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text, batch_size=self.BATCH_SIZE))).tolist()


@lru_cache(maxsize=4)
def _embeddings(provider: str, model: str, cache_dir: str, api_key: str | None) -> Embeddings:
    if provider == "fastembed":
        return FastEmbedEmbeddings(model_name=model, cache_dir=cache_dir)
    if not api_key:
        raise LLMConfigError("EMBEDDINGS_PROVIDER=google needs GOOGLE_API_KEY in .env.")
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(model=model, google_api_key=api_key)
