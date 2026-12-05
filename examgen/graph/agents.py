"""How nodes talk to the chat models: tool-calling steps and validated structured output (plan §10.2).

* ``agent_step`` runs one turn of a tool-using agent (the model may answer or request tool calls).
* ``structured_call`` asks for a structured object, validates it with the run's context, and on failure
  re-asks once with the error text. A second failure raises ``AgentOutputError``.

Both go through ``invoke_with_retry`` (backoff on 429/5xx) and report the messages they added to the
agent's channel plus the usage they consumed, so nodes stay simple partial-update functions.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel, ValidationError

from examgen.graph.prompts import TOOL_BUDGET_EXHAUSTED, repair_instruction
from examgen.graph.state import UsageStats
from examgen.llm import invoke_with_retry

M = TypeVar("M", bound=BaseModel)


class AgentOutputError(RuntimeError):
    """An agent's structured output stayed invalid after the repair attempt."""

    def __init__(self, schema: str, error: str, messages: list[AnyMessage] | None = None,
                 usage: UsageStats | None = None) -> None:
        super().__init__(f"{schema} output was invalid after one repair attempt: {error}")
        self.schema = schema
        self.error = error
        self.messages = messages or []      # what the attempts added to the agent's channel
        self.usage = usage or UsageStats()


def message_text(message: BaseMessage | str) -> str:
    """The text of a message whose content is a string or a list of parts (as Gemini returns)."""
    content = message if isinstance(message, str) else message.content
    if isinstance(content, str):
        return content
    parts = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict) and part.get("type") == "text":
            parts.append(str(part.get("text", "")))
    return "".join(parts)


def usage_of(message: BaseMessage | None) -> UsageStats:
    """One LLM call, with the token counts the provider reported."""
    metadata = getattr(message, "usage_metadata", None) or {}
    return UsageStats(llm_calls=1, input_tokens=int(metadata.get("input_tokens", 0) or 0),
                      output_tokens=int(metadata.get("output_tokens", 0) or 0))


def describe_error(exc: Exception) -> str:
    """A compact, model-readable description of a validation or parsing error."""
    if isinstance(exc, ValidationError):
        lines = []
        for err in exc.errors(include_url=False):
            where = ".".join(str(p) for p in err.get("loc", ()))
            message = str(err.get("msg", "")).removeprefix("Value error, ")
            lines.append(f"{where}: {message}" if where else message)
        return "; ".join(lines)[:3000]
    return f"{type(exc).__name__}: {exc}"[:3000]


def dangling_tool_calls(messages: Sequence[BaseMessage]) -> list[ToolMessage]:
    """Placeholder results for tool calls that were never answered (the tool budget ran out).

    Providers reject a conversation where a tool call has no result, so a finalize step closes them first.
    """
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    closing = []
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["id"] not in answered:
                    closing.append(ToolMessage(content=json.dumps({"error": TOOL_BUDGET_EXHAUSTED}),
                                               tool_call_id=call["id"], name=call["name"], status="error"))
    return closing


@dataclass
class StepResult:
    message: AIMessage
    usage: UsageStats


def agent_step(llm: BaseChatModel, tools: Sequence[BaseTool], messages: Sequence[AnyMessage], *,
               sleep: Callable[[float], None] = time.sleep) -> StepResult:
    """One turn of a tool-using agent: the reply is a final message or a batch of tool calls."""
    bound = llm.bind_tools(list(tools)) if tools else llm
    reply = invoke_with_retry(bound, list(messages), sleep=sleep)
    if not isinstance(reply, AIMessage):
        reply = AIMessage(content=message_text(reply) if isinstance(reply, BaseMessage) else str(reply))
    return StepResult(message=reply, usage=usage_of(reply))


@dataclass
class StructuredResult(Generic[M]):
    value: M
    messages: list[AnyMessage]          # what the call added to the agent's channel
    usage: UsageStats
    repaired: bool = False
    warnings: list[str] = field(default_factory=list)


def _raw_text(raw: Any, parsed: BaseModel | None) -> str:
    if isinstance(raw, BaseMessage):
        text = message_text(raw)
        if text:
            return text
        calls = getattr(raw, "tool_calls", None)
        if calls:
            return json.dumps(calls[0].get("args", {}), ensure_ascii=False)
    if parsed is not None:
        return parsed.model_dump_json()
    return ""


def structured_call(llm: BaseChatModel, schema: type[M], messages: Sequence[AnyMessage], *,
                    context: dict[str, Any] | None = None,
                    normalize: Callable[[M], M] | None = None,
                    output_kwargs: dict[str, Any] | None = None,
                    wire_schema: type[BaseModel] | dict[str, Any] | None = None,
                    sleep: Callable[[float], None] = time.sleep) -> StructuredResult[M]:
    """Ask for a ``schema`` object and validate it with ``context``; repair once on failure.

    ``normalize`` applies mechanical fixes (keys, marks, ordering) before the context validation, so the
    model is only asked to repair what code cannot fix. ``wire_schema`` is what the model is shown, when that
    differs from ``schema`` (see ``examgen.llm.structured_schema``); the reply is always validated against ``schema``.
    """
    runnable = llm.with_structured_output(wire_schema or schema, include_raw=True, **(output_kwargs or {}))
    conversation: list[AnyMessage] = list(messages)
    added: list[AnyMessage] = []
    usage = UsageStats()
    error = ""
    for attempt in range(2):
        result = invoke_with_retry(runnable, conversation, sleep=sleep)
        raw = result.get("raw") if isinstance(result, dict) else None
        parsed = result.get("parsed") if isinstance(result, dict) else result
        parsing_error = result.get("parsing_error") if isinstance(result, dict) else None
        raw_message = raw if isinstance(raw, AIMessage) else AIMessage(content=_raw_text(raw, parsed))
        if raw_message.tool_calls and not message_text(raw_message):
            # some providers return structured output as a tool call; keep the channel free of dangling calls
            raw_message = AIMessage(content=_raw_text(raw_message, parsed), usage_metadata=raw_message.usage_metadata,
                                    id=raw_message.id)
        added.append(raw_message)
        usage = UsageStats(**{k: getattr(usage, k) + getattr(usage_of(raw_message), k) for k in UsageStats.model_fields})
        try:
            if parsing_error is not None or parsed is None:
                raise parsing_error if isinstance(parsing_error, Exception) else ValueError(
                    str(parsing_error or "no structured output was returned"))
            if not isinstance(parsed, schema):
                parsed = schema.model_validate(parsed)
            value = normalize(parsed) if normalize else parsed
            value = schema.model_validate(value.model_dump(), context=context or {})
            return StructuredResult(value=value, messages=added, usage=usage, repaired=attempt > 0)
        except (ValidationError, ValueError, TypeError) as exc:
            error = describe_error(exc)
            if attempt == 1:
                break
            repair = HumanMessage(repair_instruction(error, _raw_text(raw_message, None)))
            conversation += [raw_message, repair]
            added.append(repair)
    raise AgentOutputError(schema.__name__, error, added, usage)
