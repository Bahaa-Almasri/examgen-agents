"""LangChain tools the agents call (RAG search, catalog, novelty, calculator).

``build_tools(ctx)`` builds every tool for one generation. The graph then hands each agent its own subset
(see ``examgen.graph.nodes.AGENT_TOOLSETS``).
"""

from __future__ import annotations

from langchain_core.tools import BaseTool

from examgen.tools.base import ALL_TOOL_NAMES, ToolContext


def build_tools(ctx: ToolContext) -> dict[str, BaseTool]:
    """Every agent tool, bound to ``ctx`` (course, sources, alreadyOnExam), keyed by tool name."""
    from examgen.tools.calculator import make_calculate
    from examgen.tools.catalog import make_course_catalog
    from examgen.tools.novelty import make_check_novelty
    from examgen.tools.retrieval import make_search_lectures, make_search_question_bank

    tools = [
        make_search_lectures(ctx),
        make_search_question_bank(ctx),
        make_course_catalog(ctx),
        make_check_novelty(ctx),
        make_calculate(),
    ]
    by_name = {tool.name: tool for tool in tools}
    missing = set(ALL_TOOL_NAMES) - set(by_name)
    if missing:
        raise RuntimeError(f"tools with unexpected names; missing: {sorted(missing)}")
    return by_name
