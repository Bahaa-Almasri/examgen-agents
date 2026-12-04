"""The LangGraph state of one generation (plan §9).

One thread (``thread_id = generationId``) holds every turn of a generation. Every field has a default:
the first invocation supplies ``generation_id``, ``course_id`` and ``request``, and a feedback turn invokes
the same thread with only ``{"pending_feedback": ...}``. Nodes return partial dicts, never the whole state.

Channels with reducers:

* ``*_messages`` use ``add_messages``: one scoped history per agent. ``RemoveMessage(id=REMOVE_ALL_MESSAGES)``
  clears a channel when a new problem or review round starts.
* ``problem_drafts``, ``revision_notes``, ``sources_seen`` and ``novelty_results`` use ``merge_dict``: an
  update adds or replaces keys, and a key set to ``None`` is deleted.
* ``usage`` sums field-wise and ``step_log`` appends.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

from examgen.contract import ExamDraft, GenerationRequest, QualityReport, SourceKind
from examgen.graph.schemas import ExamPlan, FeedbackPlan, IntakeResult, ProblemDraft, ReviewReport
from examgen.tools.base import NoveltyMatch

Status = Literal["Running", "Completed", "NeedsClarification", "Rejected", "Failed"]
Channel = Literal["intake_messages", "planner_messages", "author_messages", "reviewer_messages"]


def merge_dict(a: dict | None, b: dict | None) -> dict:
    """Reducer: ``b``'s keys replace ``a``'s; a key whose new value is None is removed."""
    merged = dict(a or {})
    for key, value in (b or {}).items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


class UsageStats(BaseModel):
    """LLM and tool usage, summed over every turn of the generation."""

    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def add_usage(a: UsageStats | dict | None, b: UsageStats | dict | None) -> UsageStats:
    """Reducer: field-wise sum."""
    left = UsageStats.model_validate(a or {})
    right = UsageStats.model_validate(b or {})
    return UsageStats(**{name: getattr(left, name) + getattr(right, name) for name in UsageStats.model_fields})


class CourseProfile(BaseModel):
    """What the agents know about the course before using any tool (set by ``load_context``)."""

    course_id: str
    course_code: str
    course_title: str
    units: list[str] = Field(default_factory=list)
    document_count: int = 0
    lecture_chunk_count: int = 0
    bank_question_count: int = 0
    past_exam_question_count: int = 0
    catalog_summary: str = ""            # the course_catalog tool's JSON, for the Analyst's prompt

    @property
    def has_material(self) -> bool:
        return self.lecture_chunk_count + self.bank_question_count + self.past_exam_question_count > 0


class Hints(BaseModel):
    """Deterministic pre-checks on the request (``load_context``) that the Analyst must respect.

    ``blocking`` problems end the turn in NeedsClarification without calling an LLM (for example a course
    with no material). Unknown units and contradictory numbers force a clarification on the first turn;
    once the instructor has answered, the Analyst may resolve them.
    """

    blocking: list[str] = Field(default_factory=list)
    unknown_units: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    valid_units: list[str] = Field(default_factory=list)

    @property
    def needs_clarification(self) -> bool:
        return bool(self.unknown_units or self.contradictions)

    def questions(self) -> list[str]:
        """Clarifying questions that follow directly from the hints."""
        questions = list(self.blocking)
        if self.unknown_units:
            questions.append(f"The course has no unit named {', '.join(repr(u) for u in self.unknown_units)}. "
                             f"Which of these units should the exam cover: {', '.join(self.valid_units)}?")
        questions += self.contradictions
        return questions


class SourceRef(BaseModel):
    """A citable source a tool returned during this generation, keyed by its citation id."""

    chunk_id: str                        # lecture chunkId, or "{setId}#{questionId}" for a question
    source_kind: SourceKind
    source_id: str                       # document externalId, or the question's externalId
    title: str
    location: Optional[str] = None
    unit: Optional[str] = None
    set_id: Optional[str] = None         # question sources only
    text: str = ""                       # the snippet the tool returned, shown to later agents


class ExamGenState(BaseModel):
    # identity and inputs
    generation_id: str = ""
    course_id: str = ""
    request: Optional[GenerationRequest] = None
    course_profile: Optional[CourseProfile] = None
    hints: Optional[Hints] = None
    turn: int = 0

    # scoped conversation histories (one per agent)
    intake_messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)
    planner_messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)
    author_messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)
    reviewer_messages: Annotated[list[AnyMessage], add_messages] = Field(default_factory=list)

    # intake / feedback
    intake: Optional[IntakeResult] = None
    feedback_plan: Optional[FeedbackPlan] = None
    pending_feedback: Optional[str] = None
    feedback_history: list[str] = Field(default_factory=list)

    # planning
    plan: Optional[ExamPlan] = None
    planner_tool_rounds: int = 0

    # authoring
    author_queue: list[str] = Field(default_factory=list)          # problem keys still to write
    current_problem_key: Optional[str] = None
    author_tool_rounds: int = 0
    problem_drafts: Annotated[dict[str, ProblemDraft], merge_dict] = Field(default_factory=dict)
    revision_notes: Annotated[dict[str, list[str]], merge_dict] = Field(default_factory=dict)

    # review
    review_targets: list[str] = Field(default_factory=list)
    review: Optional[ReviewReport] = None
    reviewer_tool_rounds: int = 0
    revision_round: int = 0
    max_revision_rounds: int = 2

    # what the tools returned in this generation
    sources_seen: Annotated[dict[str, SourceRef], merge_dict] = Field(default_factory=dict)
    novelty_results: Annotated[dict[str, NoveltyMatch], merge_dict] = Field(default_factory=dict)

    # output
    status: Status = "Running"
    clarification: list[str] = Field(default_factory=list)
    rejection_reason: Optional[str] = None
    error: Optional[str] = None
    draft: Optional[ExamDraft] = None
    report: Optional[QualityReport] = None
    draft_version: int = 0
    quality_score: Optional[float] = None
    warnings: list[str] = Field(default_factory=list)              # this turn's warnings
    usage: Annotated[UsageStats, add_usage] = Field(default_factory=UsageStats)
    step_log: Annotated[list[str], operator.add] = Field(default_factory=list)

    @classmethod
    def from_values(cls, values: dict[str, Any] | ExamGenState) -> ExamGenState:
        """Re-validate ``graph.get_state(config).values`` (a dict) into the model."""
        return values if isinstance(values, cls) else cls.model_validate(values)


#: Every Pydantic model and Enum stored in the state, for the checkpoint serializer's allow-list.
def checkpoint_types() -> list[tuple[str, str]]:
    import enum

    from examgen import contract
    from examgen.graph import schemas
    from examgen.tools import base

    found: set[tuple[str, str]] = set()
    for module in (contract, schemas, base):
        for name, obj in vars(module).items():
            if isinstance(obj, type) and obj.__module__ == module.__name__ and (
                    issubclass(obj, BaseModel) or issubclass(obj, enum.Enum)):
                found.add((module.__name__, name))
    for model in (ExamGenState, UsageStats, CourseProfile, Hints, SourceRef):
        found.add((model.__module__, model.__name__))
    return sorted(found)
