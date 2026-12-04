"""Shared building blocks for the agents' tools: names, the per-run context, result models, JSON output.

Every tool is built per generation from a ``ToolContext``. Tools close over ``ctx.course_id``, so the LLM
can never reach another course's material. A tool returns a compact JSON string, which becomes the
content of its ToolMessage. Result models serialize with camelCase keys, like the HTTP contract.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, computed_field
from pydantic.alias_generators import to_camel

from examgen.contract import (
    Difficulty,
    ExamType,
    NoveltyVerdict,
    QuestionSetKind,
    QuestionType,
    SourceKind,
    SourceQuestion,
    SourceSelection,
)

if TYPE_CHECKING:
    from examgen.config import Settings
    from examgen.ports import KnowledgeBase

TOOL_SEARCH_LECTURES = "search_lectures"
TOOL_SEARCH_QUESTION_BANK = "search_question_bank"
TOOL_COURSE_CATALOG = "course_catalog"
TOOL_CHECK_NOVELTY = "check_novelty"
TOOL_CALCULATE = "calculate"
ALL_TOOL_NAMES = (TOOL_SEARCH_LECTURES, TOOL_SEARCH_QUESTION_BANK, TOOL_COURSE_CATALOG,
                  TOOL_CHECK_NOVELTY, TOOL_CALCULATE)

MAX_TOOL_OUTPUT_CHARS = 4000
MAX_SNIPPET_CHARS = 600


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool may use during one generation."""

    course_id: str
    settings: Settings
    kb: KnowledgeBase
    sources: SourceSelection = field(default_factory=SourceSelection)
    already_on_exam: tuple[SourceQuestion, ...] = ()


class ToolModel(BaseModel):
    """Base for tool results: camelCase JSON keys, accepts snake_case names too."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, validate_by_alias=True,
                              serialize_by_alias=True, extra="ignore")


class LectureHit(ToolModel):
    """A lecture passage returned by ``search_lectures``. Cite it by ``chunkId``."""

    chunk_id: str
    document_id: str
    title: str
    location: str | None = None
    unit: str | None = None
    text: str


class HitOption(ToolModel):
    text: str
    is_correct: bool = False


class QuestionHit(ToolModel):
    """A bank or past-exam question returned by ``search_question_bank``. Cite it by ``citeAs``."""

    question_id: str
    set_id: str
    set_title: str
    set_kind: QuestionSetKind
    exam_type: ExamType | None = None
    unit: str | None = None
    difficulty: Difficulty | None = None
    question_type: QuestionType
    problem_label: str | None = None
    problem_intro: str | None = None
    question_text: str
    options: list[HitOption] = Field(default_factory=list)
    correct_answer: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cite_as(self) -> str:
        return f"{self.set_id}#{self.question_id}"


class UnitCoverage(ToolModel):
    unit: str
    lecture_chunks: int = 0
    bank_questions: int = 0
    bank_by_type: dict[str, int] = Field(default_factory=dict)
    bank_by_difficulty: dict[str, int] = Field(default_factory=dict)
    past_exam_questions: int = 0


class PastExamInfo(ToolModel):
    set_id: str
    title: str
    exam_type: ExamType | None = None
    held_on: date | None = None
    question_count: int = 0
    units: list[str] = Field(default_factory=list)


class CourseCatalog(ToolModel):
    """What ``course_catalog`` returns: coverage per unit and the list of past exams."""

    course_code: str
    course_title: str
    document_count: int = 0
    lecture_chunk_count: int = 0
    bank_question_count: int = 0
    past_exam_question_count: int = 0
    units: list[UnitCoverage] = Field(default_factory=list)
    past_exams: list[PastExamInfo] = Field(default_factory=list)


class NoveltyItem(ToolModel):
    """One text to check: a draft question, keyed by its question key (``p1q2``)."""

    key: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=8000)


class NoveltyMatch(ToolModel):
    """Novelty result for one item.

    The ``closest*`` fields describe the most similar Bank or PastExam question (null when the course has
    none). ``duplicateOf`` names a near-duplicate among the other checked items (their key) or in
    ``alreadyOnExam`` (``alreadyOnExam[i]``), with its similarity.
    """

    key: str
    max_similarity: float = Field(ge=0, le=1)
    verdict: NoveltyVerdict
    closest_source_kind: SourceKind | None = None
    closest_source_id: str | None = None
    closest_source_title: str | None = None
    closest_text: str | None = None
    duplicate_of: str | None = None
    duplicate_similarity: float | None = Field(default=None, ge=0, le=1)


class CalcResult(ToolModel):
    """What ``calculate`` returns: a result, or an error message."""

    expression: str
    result: float | None = None
    error: str | None = None


def novelty_verdict(similarity: float, settings: Settings) -> NoveltyVerdict:
    """Map a cosine similarity to a verdict using the configured thresholds."""
    if similarity >= settings.novelty_too_similar:
        return NoveltyVerdict.TooSimilar
    if similarity >= settings.novelty_similar:
        return NoveltyVerdict.Similar
    return NoveltyVerdict.Ok


def truncate(text: str, limit: int = MAX_SNIPPET_CHARS) -> str:
    """Shorten text to ``limit`` characters, marking the cut with an ellipsis."""
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _dump(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", exclude_none=True)
    return value


def to_tool_json(result: BaseModel | Sequence[BaseModel] | dict[str, Any],
                 max_chars: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    """Compact JSON for a ToolMessage. Lists lose items from the end until the text fits ``max_chars``."""

    def render(payload: Any) -> str:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    if isinstance(result, (list, tuple)):
        items = [_dump(item) for item in result]
        text = render(items)
        while len(text) > max_chars and items:
            items.pop()
            text = render(items)
        return text
    return render(_dump(result))
