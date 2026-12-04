"""Wire the nodes and routers into the compiled LangGraph (plan §11).

``build_graph(deps)`` returns the compiled graph with an in-memory checkpointer. One thread per generation:
``run_config(generation_id)`` gives the config, and feedback turns invoke the same thread.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from examgen.contract import MAX_PROBLEMS, GenerationRequest
from examgen.graph import routers as r
from examgen.graph.nodes import GraphDeps, Nodes, make_tool_node
from examgen.graph.state import ExamGenState, checkpoint_types

NodeFn = Callable[[ExamGenState], dict[str, Any]]


def make_checkpointer() -> MemorySaver:
    """An in-memory checkpointer whose serializer knows every model and enum kept in the state."""
    return MemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=checkpoint_types()))


def recursion_limit(request: GenerationRequest | None, max_revision_rounds: int) -> int:
    """Enough steps for the largest exam the request allows, with every tool round and revision."""
    problems = (request.problem_count if request and request.problem_count else MAX_PROBLEMS)
    per_problem = 2 + 2 * r.AUTHOR_TOOL_ROUNDS + 1                      # prepare, author/tools, finalize
    review = 2 + 2 * r.REVIEWER_TOOL_ROUNDS + 2                         # prepare, reviewer/tools, finalize, queue
    planning = 2 + 2 * r.PLANNER_TOOL_ROUNDS + 1
    return 10 + planning + (problems * per_problem + review) * (max_revision_rounds + 1)


def run_config(generation_id: str, request: GenerationRequest | None = None,
               max_revision_rounds: int = 2) -> dict[str, Any]:
    return {"configurable": {"thread_id": generation_id},
            "recursion_limit": max(150, recursion_limit(request, max_revision_rounds))}


def _logged(name: str, fn: NodeFn) -> NodeFn:
    """Append the node's name to ``step_log`` (progress and the printer read it)."""

    def node(state: ExamGenState) -> dict[str, Any]:
        update = dict(fn(state) or {})
        update["step_log"] = [name]
        return update

    node.__name__ = name
    return node


def build_graph(deps: GraphDeps, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    nodes = Nodes(deps)
    builder = StateGraph(ExamGenState)

    def add(name: str, fn: NodeFn) -> None:
        builder.add_node(name, _logged(name, fn))

    add(r.LOAD_CONTEXT, nodes.load_context)
    add(r.INTAKE, nodes.intake)
    add(r.FINISH_CLARIFY, nodes.finish_clarify)
    add(r.FINISH_REJECT, nodes.finish_reject)
    add(r.PLANNER_PREPARE, nodes.planner_prepare)
    add(r.PLANNER, nodes.planner)
    add(r.PLANNER_TOOLS, make_tool_node(nodes, "planner_messages", "planner_tool_rounds", "planner"))
    add(r.PLAN_FINALIZE, nodes.plan_finalize)
    add(r.AUTHOR_PREPARE, nodes.author_prepare)
    add(r.AUTHOR, nodes.author)
    add(r.AUTHOR_TOOLS, make_tool_node(nodes, "author_messages", "author_tool_rounds", "author"))
    add(r.AUTHOR_FINALIZE, nodes.author_finalize)
    add(r.REVIEWER_PREPARE, nodes.reviewer_prepare)
    add(r.REVIEWER, nodes.reviewer)
    add(r.REVIEWER_TOOLS, make_tool_node(nodes, "reviewer_messages", "reviewer_tool_rounds", "reviewer"))
    add(r.REVIEW_FINALIZE, nodes.review_finalize)
    add(r.QUEUE_REVISIONS, nodes.queue_revisions)
    add(r.INTERPRET_FEEDBACK, nodes.interpret_feedback)
    add(r.ASSEMBLE, nodes.assemble)

    builder.add_edge(START, r.LOAD_CONTEXT)
    builder.add_conditional_edges(r.LOAD_CONTEXT, r.route_entry, [r.FINISH_CLARIFY, r.INTERPRET_FEEDBACK, r.INTAKE])
    builder.add_conditional_edges(r.INTAKE, r.route_after_intake, [r.PLANNER_PREPARE, r.FINISH_CLARIFY, r.FINISH_REJECT])
    builder.add_conditional_edges(r.INTERPRET_FEEDBACK, r.route_after_feedback,
                                  [r.AUTHOR_PREPARE, r.PLANNER_PREPARE, r.FINISH_CLARIFY])

    for agent, tools, finalize, limit in [
        (r.PLANNER, r.PLANNER_TOOLS, r.PLAN_FINALIZE, r.PLANNER_TOOL_ROUNDS),
        (r.AUTHOR, r.AUTHOR_TOOLS, r.AUTHOR_FINALIZE, r.AUTHOR_TOOL_ROUNDS),
        (r.REVIEWER, r.REVIEWER_TOOLS, r.REVIEW_FINALIZE, r.REVIEWER_TOOL_ROUNDS),
    ]:
        channel, counter = f"{agent}_messages", f"{agent}_tool_rounds"
        builder.add_conditional_edges(agent, r.route_tools(channel, counter, limit), {"tools": tools, "done": finalize})
        builder.add_conditional_edges(tools, r.route_after_tools(counter, limit), {"agent": agent, "done": finalize})

    builder.add_edge(r.PLANNER_PREPARE, r.PLANNER)
    builder.add_edge(r.PLAN_FINALIZE, r.AUTHOR_PREPARE)
    builder.add_edge(r.AUTHOR_PREPARE, r.AUTHOR)
    builder.add_conditional_edges(r.AUTHOR_FINALIZE, r.route_after_author, [r.AUTHOR_PREPARE, r.REVIEWER_PREPARE])
    builder.add_edge(r.REVIEWER_PREPARE, r.REVIEWER)
    builder.add_conditional_edges(r.REVIEW_FINALIZE, r.route_after_review, [r.ASSEMBLE, r.QUEUE_REVISIONS])
    builder.add_edge(r.QUEUE_REVISIONS, r.AUTHOR_PREPARE)
    for terminal in (r.ASSEMBLE, r.FINISH_CLARIFY, r.FINISH_REJECT):
        builder.add_edge(terminal, END)

    return builder.compile(checkpointer=checkpointer if checkpointer is not None else make_checkpointer())


def export_mermaid(graph: CompiledStateGraph, path: Path) -> Path:
    """Write the compiled graph as a Mermaid diagram (``docs/graph.mmd``)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(graph.get_graph().draw_mermaid(), encoding="utf-8")
    return path


def structure_graph() -> CompiledStateGraph:
    """The graph with inert dependencies: for drawing its structure, never for running it."""
    from examgen.config import Settings

    def no_llm(role: str) -> Any:
        raise RuntimeError("structure_graph() cannot run generations")

    return build_graph(GraphDeps(settings=Settings(_env_file=None), kb=None,  # type: ignore[arg-type]
                                 llm_factory=no_llm))
