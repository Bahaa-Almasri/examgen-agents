"""Turn graph steps into JSON events for the demo console.

One event per finished step: the node and its agent, the messages it added (tool calls and tool results
included), the partial update it returned and the reducer that merges each key, the checkpoint saved after
it, any structured output it produced, and the route the graph takes next with the state values behind it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, RemoveMessage, ToolMessage
from pydantic import BaseModel

from examgen.graph import routers as r
from examgen.graph.agents import message_text
from examgen.graph.state import ExamGenState, UsageStats
from examgen.runtime.runner import CHANNEL_AGENTS, StepEvent, node_agent

MAX_CONTENT_CHARS = 12_000
ORCHESTRATOR = "Orchestrator"

REDUCERS: dict[str, str] = {
    **dict.fromkeys(CHANNEL_AGENTS, "add_messages"),
    **dict.fromkeys(("problem_drafts", "revision_notes", "sources_seen", "novelty_results"), "merge_dict"),
    "usage": "add_usage",
    "step_log": "operator.add",
}

STRUCTURED_FIELDS = ("intake", "feedback_plan", "plan", "review", "draft", "report")

LLM_NODES = {r.INTAKE, r.INTERPRET_FEEDBACK, r.PLANNER, r.PLAN_FINALIZE, r.AUTHOR, r.AUTHOR_FINALIZE,
             r.REVIEWER, r.REVIEW_FINALIZE}
TOOL_NODES = {r.PLANNER_TOOLS, r.AUTHOR_TOOLS, r.REVIEWER_TOOLS}

# agent node -> (message channel, tool-round counter, round limit)
AGENT_LOOPS = {
    r.PLANNER: ("planner_messages", "planner_tool_rounds", r.PLANNER_TOOL_ROUNDS),
    r.AUTHOR: ("author_messages", "author_tool_rounds", r.AUTHOR_TOOL_ROUNDS),
    r.REVIEWER: ("reviewer_messages", "reviewer_tool_rounds", r.REVIEWER_TOOL_ROUNDS),
}
TOOL_LOOPS = {r.PLANNER_TOOLS: r.PLANNER, r.AUTHOR_TOOLS: r.AUTHOR, r.REVIEWER_TOOLS: r.REVIEWER}

ROUTERS = {
    r.LOAD_CONTEXT: "route_entry",
    r.INTAKE: "route_after_intake",
    r.INTERPRET_FEEDBACK: "route_after_feedback",
    r.AUTHOR_FINALIZE: "route_after_author",
    r.REVIEW_FINALIZE: "route_after_review",
    **{agent: f"route_{agent}_tools" for agent in AGENT_LOOPS},
    **{tools: f"route_after_{agent}_tools" for tools, agent in TOOL_LOOPS.items()},
}


def agent_of(node: str) -> str:
    agent = node_agent(node)
    if node == r.QUEUE_REVISIONS:
        return "QualityReviewer"
    return agent.value if agent is not None else ORCHESTRATOR


def kind_of(node: str) -> str:
    """llm: calls the model; tools: runs tool calls; code: deterministic Python."""
    if node in LLM_NODES:
        return "llm"
    if node in TOOL_NODES:
        return "tools"
    return "code"


def to_json(value: Any) -> Any:
    if isinstance(value, BaseModel):
        dump = getattr(value, "to_json_dict", None)
        return dump() if callable(dump) else value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_json(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _clip(text: str, limit: int = MAX_CONTENT_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def message_json(message: BaseMessage, channel: str) -> dict[str, Any] | None:
    kind = type(message).__name__
    if kind not in ("SystemMessage", "HumanMessage", "AIMessage", "ToolMessage"):
        return None
    text = message_text(message)
    calls = message.tool_calls if isinstance(message, AIMessage) else []
    return {
        "id": message.id,
        "channel": channel,
        "agent": CHANNEL_AGENTS[channel].value,
        "type": kind,
        "content": _clip(text),
        "chars": len(text),
        "toolCalls": [{"id": str(c.get("id") or ""), "name": c["name"], "args": to_json(c.get("args") or {})}
                      for c in calls],
        "toolCallId": message.tool_call_id if isinstance(message, ToolMessage) else None,
        "toolName": message.name if isinstance(message, ToolMessage) else None,
        "status": message.status if isinstance(message, ToolMessage) else None,
    }


def _describe(key: str, value: Any) -> str:
    if key in CHANNEL_AGENTS:
        items = list(value or [])
        added = [type(m).__name__ for m in items if not isinstance(m, RemoveMessage)]
        parts = ["history cleared"] if len(added) < len(items) else []
        if added:
            parts.append(f"+{len(added)} ({', '.join(added)})")
        return " · ".join(parts) or "no change"
    if isinstance(value, UsageStats):
        tokens = value.input_tokens + value.output_tokens
        return f"+{value.llm_calls} LLM calls, +{value.tool_calls} tool calls, +{tokens} tokens"
    if isinstance(value, BaseModel):
        return type(value).__name__
    if isinstance(value, dict):
        if not value:
            return "{}"
        keys = [f"remove {k}" if v is None else str(k) for k, v in value.items()]
        return ", ".join(keys) if len(keys) <= 6 else f"{len(keys)} keys"
    if isinstance(value, list):
        if all(isinstance(v, str) and len(v) <= 40 for v in value) and len(value) <= 6:
            return "[" + ", ".join(value) + "]"
        return f"{len(value)} items"
    if isinstance(value, str):
        return _clip(value, 120)
    return str(value)


def update_entries(update: dict[str, Any]) -> list[dict[str, str]]:
    """The keys a node returned, with the reducer LangGraph merges each one with."""
    return [{"key": key, "reducer": REDUCERS.get(key, "replace"), "summary": _describe(key, value)}
            for key, value in update.items()]


def state_summary(state: ExamGenState) -> dict[str, Any]:
    """A compact, JSON-friendly view of every state field."""
    out: dict[str, Any] = {}
    for name in ExamGenState.model_fields:
        value = getattr(state, name)
        if name in CHANNEL_AGENTS:
            out[name] = f"{len(value)} messages"
        elif name == "step_log":
            out[name] = f"{len(value)} steps"
        elif name == "usage":
            out[name] = value.model_dump()
        elif isinstance(value, BaseModel):
            out[name] = type(value).__name__
        elif isinstance(value, dict):
            out[name] = sorted(value) if len(value) <= 8 else f"{len(value)} entries"
        elif isinstance(value, list):
            short = len(value) <= 6 and all(isinstance(v, str) and len(v) <= 80 for v in value)
            out[name] = list(value) if short else f"{len(value)} items"
        elif isinstance(value, str):
            out[name] = _clip(value, 160)
        else:
            out[name] = value
    return out


def state_delta(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"key": key, "before": before.get(key), "after": value}
            for key, value in after.items() if before.get(key) != value]


def structured_outputs(update: dict[str, Any]) -> list[dict[str, Any]]:
    found = [{"field": field, "schema": type(value).__name__, "key": None, "data": to_json(value)}
             for field in STRUCTURED_FIELDS if isinstance(value := update.get(field), BaseModel)]
    for key, draft in (update.get("problem_drafts") or {}).items():
        if draft is not None:
            found.append({"field": "problem_drafts", "schema": type(draft).__name__, "key": key,
                          "data": to_json(draft)})
    return found


def code_tool_calls(event: StepEvent) -> list[dict[str, Any]]:
    """Tools that nodes call directly from Python, outside the agents' tool loops."""
    calls: list[dict[str, Any]] = []
    if event.node == r.LOAD_CONTEXT and event.state.course_profile is not None:
        calls.append({"name": "course_catalog", "purpose": "course summary for the Request Analyst's prompt",
                      "result": event.state.course_profile.catalog_summary})
    novelty = event.update.get("novelty_results")
    if event.node == r.REVIEW_FINALIZE and novelty:
        calls.append({"name": "check_novelty", "purpose": "novelty of every drafted question, re-checked by code",
                      "result": to_json(novelty)})
    if event.node == r.ASSEMBLE:
        usage = event.update.get("usage")
        count = usage.tool_calls if isinstance(usage, UsageStats) else 0
        if count:
            calls.append({"name": "check_novelty / search_lectures",
                          "purpose": f"final novelty scores and citations ({count} calls)", "result": None})
    return calls


def _last_ai(state: ExamGenState, channel: str) -> AIMessage | None:
    messages = getattr(state, channel)
    return messages[-1] if messages and isinstance(messages[-1], AIMessage) else None


def route_reason(node: str, state: ExamGenState) -> str:
    """The state values the router read, in words."""
    if node == r.LOAD_CONTEXT:
        if state.hints is not None and state.hints.blocking:
            return "pre-check blocked the request: " + state.hints.blocking[0]
        if state.pending_feedback is not None and state.plan is not None and state.draft is not None:
            return f"feedback on an existing draft (turn {state.turn})"
        return "a new request" if state.turn <= 1 else f"an answer to the clarifying questions (turn {state.turn})"
    if node == r.INTAKE:
        return f'intake.decision = "{state.intake.decision}"' if state.intake else "no intake result"
    if node == r.INTERPRET_FEEDBACK:
        if state.feedback_plan is None:
            return "no feedback plan"
        reason = f'feedback_plan.action = "{state.feedback_plan.action}"'
        return reason + (f"; problems to revise: {', '.join(state.author_queue)}" if state.author_queue else "")
    if node in AGENT_LOOPS:
        channel, counter, limit = AGENT_LOOPS[node]
        last, used = _last_ai(state, channel), getattr(state, counter)
        calls = len(last.tool_calls) if last is not None else 0
        if not calls:
            return "the reply has no tool calls"
        if used >= limit:
            return f"the reply has {calls} tool call(s) but the tool budget is spent ({used} of {limit})"
        return f"the reply has {calls} tool call(s); tool rounds used {used} of {limit}"
    if node in TOOL_LOOPS:
        _, counter, limit = AGENT_LOOPS[TOOL_LOOPS[node]]
        return f"{counter} = {getattr(state, counter)} of {limit}"
    if node == r.AUTHOR_FINALIZE:
        if state.author_queue:
            return f"author_queue = [{', '.join(state.author_queue)}]: more problems to draft"
        return "author_queue is empty: every problem is drafted"
    if node == r.REVIEW_FINALIZE:
        review = state.review
        if review is None:
            return "no review report"
        flagged = review.flagged()
        return (f"review.approved = {str(review.approved).lower()}; flagged = [{', '.join(flagged)}]; "
                f"revision_round {state.revision_round} of {state.max_revision_rounds}")
    return "fixed edge"


def route_json(node: str, state: ExamGenState, next_nodes: tuple[str, ...], options: list[str]) -> dict[str, Any]:
    return {"router": ROUTERS.get(node), "chosen": next_nodes[0] if next_nodes else "__end__",
            "options": options, "reason": route_reason(node, state)}


def step_event(event: StepEvent, previous: dict[str, Any], options: dict[str, list[str]]) -> dict[str, Any]:
    summary = state_summary(event.state)
    messages = [m for channel in CHANNEL_AGENTS for item in event.update.get(channel) or []
                if not isinstance(item, RemoveMessage) and (m := message_json(item, channel)) is not None]
    return {
        "kind": "step",
        "turn": event.turn,
        "node": event.node,
        "agent": agent_of(event.node),
        "nodeKind": kind_of(event.node),
        "messages": messages,
        "update": update_entries(event.update),
        "delta": state_delta(previous, summary),
        "state": summary,
        "structured": structured_outputs(event.update),
        "codeTools": code_tool_calls(event),
        "checkpoint": {"id": event.checkpoint_id, "step": event.step, "next": list(event.next)},
        "route": route_json(event.node, event.state, event.next, options.get(event.node, [])),
        "usage": event.state.usage.model_dump(),
    }


def graph_json(graph: Any) -> dict[str, Any]:
    drawable = graph.get_graph()
    nodes = [{"id": node_id, "agent": agent_of(node_id), "kind": kind_of(node_id)} for node_id in drawable.nodes]
    edges = [{"source": e.source, "target": e.target, "conditional": bool(e.conditional),
              "label": e.data if isinstance(e.data, str) else None} for e in drawable.edges]
    return {"nodes": nodes, "edges": edges}


def route_options(graph: dict[str, Any]) -> dict[str, list[str]]:
    options: dict[str, list[str]] = {}
    for edge in graph["edges"]:
        options.setdefault(edge["source"], []).append(edge["target"])
    return options


PATH_TAGS = {
    (r.LOAD_CONTEXT, r.FINISH_CLARIFY): "pre-check",
    (r.INTAKE, r.PLANNER_PREPARE): "proceed",
    (r.INTAKE, r.FINISH_CLARIFY): "clarify",
    (r.INTAKE, r.FINISH_REJECT): "reject",
    (r.AUTHOR_FINALIZE, r.AUTHOR_PREPARE): "next problem",
    (r.REVIEW_FINALIZE, r.QUEUE_REVISIONS): "revision loop",
    (r.REVIEW_FINALIZE, r.ASSEMBLE): "assemble",
    (r.INTERPRET_FEEDBACK, r.AUTHOR_PREPARE): "feedback: revise",
    (r.INTERPRET_FEEDBACK, r.PLANNER_PREPARE): "feedback: replan",
    (r.INTERPRET_FEEDBACK, r.FINISH_CLARIFY): "feedback: clarify",
    **{(agent, tools): "tool loop" for tools, agent in TOOL_LOOPS.items()},
}


def path_tags(events: Iterable[dict[str, Any]]) -> list[str]:
    """The kinds of route a run took, in first-seen order."""
    tags: dict[str, None] = {}
    for event in events:
        if event.get("kind") == "step":
            tag = PATH_TAGS.get((event["node"], event["route"]["chosen"]))
            if tag:
                tags[tag] = None
    return list(tags)
