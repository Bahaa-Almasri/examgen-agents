"""RAG tools over the course's vector index: ``search_lectures`` and ``search_question_bank``.

Both tools are thin layers over ``ctx.kb`` (``ports.KnowledgeBase``), so they can be built and tested with
the in-memory knowledge base in ``tests/fakes.py``.
"""

from __future__ import annotations

from typing import Literal

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from examgen.contract import QuestionSetKind, QuestionType, Difficulty
from examgen.tools.base import (
    MAX_SNIPPET_CHARS,
    MAX_TOOL_OUTPUT_CHARS,
    TOOL_SEARCH_LECTURES,
    TOOL_SEARCH_QUESTION_BANK,
    HitOption,
    LectureHit,
    QuestionHit,
    to_tool_json,
    truncate,
)
from examgen.tools.base import ToolContext


class _LectureArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    unit: str | None = None
    k: int = Field(default=4, ge=1, le=8)


class _QuestionArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    kind: Literal["Bank", "PastExam"] | None = None
    unit: str | None = None
    question_type: Literal["Mcq", "TrueFalse", "FreeForm"] | None = None
    difficulty: Literal["Easy", "Medium", "Hard"] | None = None
    k: int = Field(default=5, ge=1, le=8)


def make_search_lectures(ctx: ToolContext) -> BaseTool:
    """Build a course-scoped search tool that returns citable lecture snippets."""
    def search(query: str, unit: str | None = None, k: int = 4) -> str:
        if not ctx.sources.use_lectures:
            return "[]"
        matches = ctx.kb.search_chunks(ctx.course_id, query, k=k, unit=unit,
                                       document_ids=ctx.sources.document_ids or None)
        hits = [LectureHit(chunk_id=m.chunk_id, document_id=m.document_id, title=m.title, location=m.location,
                           unit=m.unit, text=truncate(m.text, MAX_SNIPPET_CHARS)) for m in matches]
        return to_tool_json(hits, max_chars=MAX_TOOL_OUTPUT_CHARS)

    return _structured_tool(
        search, TOOL_SEARCH_LECTURES,
        "Search lecture passages in this course for grounded explanations. Cite passages by chunkId.", _LectureArgs)


def make_search_question_bank(ctx: ToolContext) -> BaseTool:
    """Build a course-scoped search tool for enabled banks and past exams."""
    def search(query: str, kind: str | None = None, unit: str | None = None, question_type: str | None = None,
               difficulty: str | None = None, k: int = 5) -> str:
        kinds: list[QuestionSetKind] = []
        if ctx.sources.use_banks:
            kinds.append(QuestionSetKind.Bank)
        if ctx.sources.use_past_exams:
            kinds.append(QuestionSetKind.PastExam)
        if kind is not None:
            kinds = [item for item in kinds if item == QuestionSetKind(kind)]
        if not kinds:
            return "[]"
        matches = ctx.kb.search_questions(
            ctx.course_id, query, k=k, kinds=kinds,
            set_ids=ctx.sources.question_set_ids or None, unit=unit,
            question_type=QuestionType(question_type) if question_type else None,
            difficulty=Difficulty(difficulty) if difficulty else None,
        )
        sets = {item.external_id: item for item in ctx.kb.list_question_sets(ctx.course_id)}
        hits = []
        for match in matches:
            stored = match.stored
            q = stored.question
            summary = sets.get(stored.set_id)
            hits.append(QuestionHit(
                question_id=q.external_id, set_id=stored.set_id, set_title=stored.set_title,
                set_kind=stored.set_kind, exam_type=summary.exam_type if summary else None,
                unit=q.unit, difficulty=q.difficulty, question_type=q.question_type,
                problem_label=q.problem_label,
                problem_intro=truncate(q.problem_intro, MAX_SNIPPET_CHARS) if q.problem_intro else None,
                question_text=truncate(q.question_text, MAX_SNIPPET_CHARS),
                options=[HitOption(text=option.option_text, is_correct=option.is_correct) for option in q.options],
                correct_answer=truncate(q.correct_answer, MAX_SNIPPET_CHARS) if q.correct_answer else None,
            ))
        return to_tool_json(hits, max_chars=MAX_TOOL_OUTPUT_CHARS)

    return _structured_tool(
        search, TOOL_SEARCH_QUESTION_BANK,
        "Search this course's question bank and past exams for examples. Cite questions by citeAs.", _QuestionArgs)


def _structured_tool(function, name: str, description: str, schema: type[BaseModel]) -> BaseTool:
    from langchain_core.tools import StructuredTool

    return StructuredTool.from_function(function, name=name, description=description, args_schema=schema)
