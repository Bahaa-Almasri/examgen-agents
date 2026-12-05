"""Readable, plain-text tracing for the multi-agent generation graph."""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, RemoveMessage, ToolMessage
from pydantic import BaseModel
from rich.console import Console

from examgen.graph.agents import message_text
from examgen.graph.state import ExamGenState
from examgen.runtime.runner import StepEvent, node_agent

TRUNCATE_AT = 300


def message_label(message: BaseMessage) -> str:
    name = type(message).__name__
    if isinstance(message, AIMessage):
        return f"{name} [TOOL CALLS]" if message.tool_calls else f"{name} [FINAL]"
    return name


def _state_summary(state: ExamGenState) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for name in type(state).model_fields:
        if name.endswith("_messages") or name == "step_log":
            continue
        value = getattr(state, name)
        if name == "usage":
            summary.update({f"usage.{k}": v for k, v in value.model_dump().items()})
        elif isinstance(value, BaseModel):
            summary[name] = type(value).__name__
        elif isinstance(value, (list, dict)):
            summary[name] = len(value)
        else:
            summary[name] = value
    return summary


class StepPrinter:
    """Print graph events, messages, state deltas and full checkpoint IDs."""

    def __init__(self, console: Console | None = None, *, verbose: bool = False, quiet: bool = False) -> None:
        self.console = console if console is not None else Console()
        self.verbose = verbose
        self.quiet = quiet
        self.previous = _state_summary(ExamGenState())

    def _print(self, text: str) -> None:
        self.console.print(text, markup=False, highlight=False)

    def _content(self, text: str) -> str:
        if self.verbose or len(text) <= TRUNCATE_AT:
            return text
        return f"{text[:TRUNCATE_AT]}... ({len(text)} chars, truncated)"

    def __call__(self, event: StepEvent) -> None:
        agent = node_agent(event.node)
        self._print(f"node: {event.node}" + (f"  (agent: {agent.value})" if agent else ""))
        if self.quiet:
            return
        for channel, messages in event.update.items():
            if not channel.endswith("_messages"):
                continue
            for message in messages or []:
                if isinstance(message, RemoveMessage):
                    continue
                label = message_label(message)
                content = self._content(message_text(message))
                if isinstance(message, ToolMessage):
                    self._print(f"{label} | {message.name} id={message.tool_call_id} status={message.status} | {content}")
                else:
                    if content or not (isinstance(message, AIMessage) and message.tool_calls):
                        self._print(f"{label} | {content}")
                    if isinstance(message, AIMessage):
                        for call in message.tool_calls:
                            args = json.dumps(call.get("args", {}), ensure_ascii=False)
                            self._print(f"{label} | {call['name']} id={call.get('id')} args={self._content(args)}")

        new = _state_summary(event.state)
        changes = [f"{name} {self.previous.get(name)}\u2192{value}"
                   for name, value in new.items() if self.previous.get(name) != value]
        if changes:
            self._print("STATE \u0394 | " + " | ".join(changes))
        self.previous = new

        outputs = []
        if event.node == "plan_finalize" and event.state.plan is not None:
            outputs.append(event.state.plan)
        if event.node == "author_finalize":
            outputs.extend(v for v in (event.update.get("problem_drafts") or {}).values() if v is not None)
        if event.node == "review_finalize" and event.state.review is not None:
            outputs.append(event.state.review)
        for value in outputs:
            self._print(type(value).__name__ + "\n" + value.model_dump_json(indent=2))
        self._print(f"CHECKPOINT | id={event.checkpoint_id} step={event.step} next={event.next}")
