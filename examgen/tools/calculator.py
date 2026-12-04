"""Custom tool ``calculate``: a safe arithmetic evaluator the agents use to check numeric answers.

Status: interface only. To be implemented by the calculator & evaluation workstream.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool


def make_calculate() -> BaseTool:
    """Build the ``calculate`` tool.

    Contract:
    - Name ``calculate`` (``TOOL_CALCULATE``). Args: ``expression: str`` (1-200 chars).
    - Evaluates with a whitelist ``ast`` walker: numbers, + - * / // % **, unary minus, parentheses,
      and whitelisted ``math`` functions and constants. No names, attributes, other calls, subscripts or
      comprehensions. Caps exponents and result size. Never uses ``eval``.
    - Returns ``to_tool_json(CalcResult)``: ``result`` on success, ``error`` (a short message) otherwise.
    """
    raise NotImplementedError("calculate is not implemented yet (calculator & evaluation workstream)")
