"""Custom tool ``course_catalog``: what the course covers, per unit, and its past exams.

Status: interface only. To be implemented by the knowledge & retrieval workstream.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool

from examgen.tools.base import ToolContext


def make_course_catalog(ctx: ToolContext) -> BaseTool:
    """Build the ``course_catalog`` tool for one generation.

    Contract:
    - Name ``course_catalog`` (``TOOL_COURSE_CATALOG``). No arguments.
    - Reads the registry and index of ``ctx.course_id`` only (ignores ``ctx.sources``: it describes the
      whole course).
    - Returns ``to_tool_json(CourseCatalog)``: one ``UnitCoverage`` per course unit (lecture chunks, bank
      questions by type and difficulty, past-exam questions) and one ``PastExamInfo`` per past exam.
    """
    raise NotImplementedError("course_catalog is not implemented yet (knowledge & retrieval workstream)")
