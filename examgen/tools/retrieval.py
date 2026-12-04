"""RAG tools over the course's vector index: ``search_lectures`` and ``search_question_bank``.

Status: interface only. To be implemented by the knowledge & retrieval workstream.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool

from examgen.tools.base import ToolContext


def make_search_lectures(ctx: ToolContext) -> BaseTool:
    """Build the ``search_lectures`` tool for one generation.

    Contract:
    - Name ``search_lectures`` (``TOOL_SEARCH_LECTURES``). Args (Pydantic ``args_schema``):
      ``query: str`` (1-500 chars), ``unit: str | None``, ``k: int = 4`` (1-8).
    - Searches the ``lectures`` collection with MMR (fetch_k=20), always filtered by ``ctx.course_id``.
      Honors ``ctx.sources``: nothing when ``useLectures`` is false; only ``documentIds`` when that list
      is non-empty. ``unit`` filters by chunk unit when given.
    - Returns ``to_tool_json(list[LectureHit])``, with each ``text`` cut to ``MAX_SNIPPET_CHARS``.
    """
    raise NotImplementedError("search_lectures is not implemented yet (knowledge & retrieval workstream)")


def make_search_question_bank(ctx: ToolContext) -> BaseTool:
    """Build the ``search_question_bank`` tool for one generation.

    Contract:
    - Name ``search_question_bank`` (``TOOL_SEARCH_QUESTION_BANK``). Args: ``query: str``,
      ``kind: Literal["Bank", "PastExam"] | None``, ``unit: str | None``,
      ``question_type: Literal["Mcq", "TrueFalse", "FreeForm"] | None``,
      ``difficulty: Literal["Easy", "Medium", "Hard"] | None``, ``k: int = 5`` (1-8).
    - Searches the ``questions`` collection filtered by ``ctx.course_id``. Honors ``ctx.sources``
      (``useBanks``, ``usePastExams``, ``questionSetIds``). Never returns questions with ``hasFigures``.
    - Returns ``to_tool_json(list[QuestionHit])`` with long texts cut to ``MAX_SNIPPET_CHARS``.
    """
    raise NotImplementedError("search_question_bank is not implemented yet (knowledge & retrieval workstream)")
