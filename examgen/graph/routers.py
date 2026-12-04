"""Conditional edges of the graph (plan §11): pure functions of the state, testable without an LLM.

Node names live here too, so the graph wiring, the routers and the tests share one spelling.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from langchain_core.messages import AIMessage

from examgen.graph.state import ExamGenState

LOAD_CONTEXT = "load_context"
INTAKE = "intake"
FINISH_CLARIFY = "finish_clarify"
FINISH_REJECT = "finish_reject"
PLANNER_PREPARE = "planner_prepare"
PLANNER = "planner"
PLANNER_TOOLS = "planner_tools"
PLAN_FINALIZE = "plan_finalize"
AUTHOR_PREPARE = "author_prepare"
AUTHOR = "author"
AUTHOR_TOOLS = "author_tools"
AUTHOR_FINALIZE = "author_finalize"
REVIEWER_PREPARE = "reviewer_prepare"
REVIEWER = "reviewer"
REVIEWER_TOOLS = "reviewer_tools"
REVIEW_FINALIZE = "review_finalize"
QUEUE_REVISIONS = "queue_revisions"
INTERPRET_FEEDBACK = "interpret_feedback"
ASSEMBLE = "assemble"

#: Tool rounds per agent step (plan §9.2).
PLANNER_TOOL_ROUNDS = 4
AUTHOR_TOOL_ROUNDS = 3
REVIEWER_TOOL_ROUNDS = 3

ToolRoute = Literal["tools", "done"]
AfterToolsRoute = Literal["agent", "done"]


def route_entry(state: ExamGenState) -> Literal["finish_clarify", "interpret_feedback", "intake"]:
    """Blocking pre-check findings end the turn; feedback on an existing draft is interpreted;
    everything else (a new request, or answers to clarifying questions) goes to intake."""
    if state.hints is not None and state.hints.blocking:
        return FINISH_CLARIFY
    if state.pending_feedback is not None and state.plan is not None and state.draft is not None:
        return INTERPRET_FEEDBACK
    return INTAKE


def route_after_intake(state: ExamGenState) -> Literal["planner_prepare", "finish_clarify", "finish_reject"]:
    decision = state.intake.decision if state.intake is not None else "clarify"
    if decision == "proceed":
        return PLANNER_PREPARE
    if decision == "reject":
        return FINISH_REJECT
    return FINISH_CLARIFY


def _last_ai(state: ExamGenState, channel: str) -> AIMessage | None:
    messages = getattr(state, channel)
    if messages and isinstance(messages[-1], AIMessage):
        return messages[-1]
    return None


def route_tools(channel: str, counter: str, limit: int) -> Callable[[ExamGenState], ToolRoute]:
    """After an agent step: run its tool calls while rounds remain, otherwise finalize."""

    def route(state: ExamGenState) -> ToolRoute:
        last = _last_ai(state, channel)
        if last is not None and last.tool_calls and getattr(state, counter) < limit:
            return "tools"
        return "done"

    route.__name__ = f"route_{channel.removesuffix('_messages')}_tools"
    return route


def route_after_tools(counter: str, limit: int) -> Callable[[ExamGenState], AfterToolsRoute]:
    """After a tool round: back to the agent, or straight to finalize when the budget is spent.

    Going straight to finalize saves an LLM call: the finalize step sees the last tool results anyway.
    """

    def route(state: ExamGenState) -> AfterToolsRoute:
        return "agent" if getattr(state, counter) < limit else "done"

    route.__name__ = f"route_after_{counter.removesuffix('_tool_rounds')}_tools"
    return route


def route_after_author(state: ExamGenState) -> Literal["author_prepare", "reviewer_prepare"]:
    return AUTHOR_PREPARE if state.author_queue else REVIEWER_PREPARE


def route_after_review(state: ExamGenState) -> Literal["assemble", "queue_revisions"]:
    """Approved, or out of revision rounds: assemble. Otherwise revise the flagged problems."""
    if state.review is None or state.review.approved or not state.review.flagged():
        return ASSEMBLE
    if state.revision_round < state.max_revision_rounds:
        return QUEUE_REVISIONS
    return ASSEMBLE


def route_after_feedback(state: ExamGenState) -> Literal["author_prepare", "planner_prepare", "finish_clarify"]:
    action = state.feedback_plan.action if state.feedback_plan is not None else "clarify"
    if action == "revise" and state.author_queue:
        return AUTHOR_PREPARE
    if action == "replan":
        return PLANNER_PREPARE
    return FINISH_CLARIFY
