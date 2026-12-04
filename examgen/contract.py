"""Wire models for the HTTP contract: the single source of truth for every request and response body.

A client deserializes these shapes directly, so the property names, enum spellings and limits below are
part of the contract. Change them only together with ``CONTRACT_VERSION``.

Conventions:
- camelCase property names on the wire (``model_dump(mode="json")`` serializes by alias).
- Enum values are PascalCase strings, exactly as declared.
- Unknown request fields are ignored. Clients must tolerate unknown response fields.
- Marks are decimals with at most 2 places; whole numbers serialize as JSON integers (``10``, not ``10.0``).
- Timestamps are ISO-8601 UTC (``2026-12-04T10:00:00Z``).

Some draft rules depend on the generation request (for example ``allowMultipleCorrect``). Pass that
context when validating a draft: ``ExamDraft.model_validate(data, context=DraftContext(request=...))``.
Without it, request-dependent rules are skipped and everything else is still enforced.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from datetime import date, datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

CONTRACT_VERSION = "1.0"

# Draft limits (also enforced by the graph's assemble step).
MAX_PROBLEMS = 10
MAX_QUESTIONS_PER_PROBLEM = 15
MAX_QUESTIONS_PER_DRAFT = 40
MCQ_MIN_OPTIONS, MCQ_MAX_OPTIONS = 3, 6
ANSWER_SPACE_LINES_MIN, ANSWER_SPACE_LINES_MAX = 3, 40
TRUE_FALSE_TEXTS = ("True", "False")

# Ingestion limits.
MAX_QUESTIONS_PER_SET = 2000
MAX_COURSE_UNITS = 50


# --------------------------------------------------------------------------------------------------
# Base model
# --------------------------------------------------------------------------------------------------


class WireModel(BaseModel):
    """Base for every wire model: camelCase aliases, accepts snake_case names too, ignores extras."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="ignore",
        # Responses always carry every field (null when empty), so response schemas list them all
        # as required.
        json_schema_serialization_defaults_required=True,
    )

    def to_json_dict(self) -> dict[str, Any]:
        """The exact JSON object that goes on the wire."""
        return self.model_dump(mode="json")


# --------------------------------------------------------------------------------------------------
# Scalars
# --------------------------------------------------------------------------------------------------

EXTERNAL_ID_PATTERN = r"^[A-Za-z0-9._-]{1,64}$"
GENERATION_ID_PATTERN = r"^gen_[0-9a-f]{32}$"
CHUNK_ID_PATTERN = r"^[A-Za-z0-9._-]{1,64}#[A-Za-z0-9._-]{1,64}$"
LANGUAGE_PATTERN = r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$"

_EXTERNAL_ID_RE = re.compile(EXTERNAL_ID_PATTERN)
_GENERATION_ID_RE = re.compile(GENERATION_ID_PATTERN)


def _not_only_dots(value: str) -> str:
    # "." and ".." match the id pattern but are path segments, and ids become file names.
    if set(value) <= {"."}:
        raise ValueError("must not consist only of dots")
    return value


ExternalId = Annotated[str, StringConstraints(pattern=EXTERNAL_ID_PATTERN), AfterValidator(_not_only_dots)]
GenerationId = Annotated[str, StringConstraints(pattern=GENERATION_ID_PATTERN)]
ChunkId = Annotated[str, StringConstraints(pattern=CHUNK_ID_PATTERN)]


def is_valid_external_id(value: str) -> bool:
    """True when ``value`` is a usable courseId / externalId (for path parameters)."""
    return bool(_EXTERNAL_ID_RE.fullmatch(value)) and set(value) != {"."}


def is_valid_generation_id(value: str) -> bool:
    return bool(_GENERATION_ID_RE.fullmatch(value))


def new_generation_id() -> str:
    """A server-generated id: ``gen_`` followed by 32 hex characters."""
    return f"gen_{secrets.token_hex(16)}"


def _finite_2dp(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("must be a finite number")
    cents = value * 100
    if abs(cents - round(cents)) > 1e-6:
        raise ValueError("must have at most 2 decimal places")
    return round(value, 2)


def _json_number(value: float) -> int | float:
    rounded = round(value, 2)
    return int(rounded) if rounded.is_integer() else rounded


def to_cents(value: float) -> int:
    """Exact integer cents for a 2-decimal mark (use for sums and comparisons)."""
    return round(value * 100)


def _marks(lo: float, hi: float) -> Any:
    return Annotated[
        float,
        Field(ge=lo, le=hi),
        AfterValidator(_finite_2dp),
        PlainSerializer(_json_number, return_type=Any, when_used="json"),
        WithJsonSchema({"type": "number", "minimum": lo, "maximum": hi,
                        "description": "Decimal with at most 2 places."}),
    ]


GradeWeight = _marks(0, 100)
TotalMarks = _marks(1, 1000)
# Weights on ingested questions are informational: any precision is accepted.
IngestedWeight = Annotated[
    float,
    Field(ge=0, le=100),
    PlainSerializer(_json_number, return_type=Any, when_used="json"),
    WithJsonSchema({"type": "number", "minimum": 0, "maximum": 100}),
]
Fraction = Annotated[float, Field(ge=0, le=1)]
Minutes = Annotated[int, Field(ge=0, le=600)]


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:  # naive timestamps are taken to be UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


UtcDateTime = Annotated[
    datetime,
    AfterValidator(_to_utc),
    PlainSerializer(_iso_utc, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _text(min_length: int = 0, max_length: int | None = None) -> Any:
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)]


# --------------------------------------------------------------------------------------------------
# Plain-text rule for generated text
# --------------------------------------------------------------------------------------------------

_HTML_TAGS = (
    "a|b|i|u|s|em|strong|p|br|hr|div|span|ul|ol|li|table|thead|tbody|tr|td|th|h[1-6]|sub|sup|code|pre|"
    "img|blockquote|font|small|big|mark"
)
_LATEX_COMMANDS = (
    "frac|dfrac|sqrt|sum|prod|int|lim|log|ln|sin|cos|tan|alpha|beta|gamma|delta|theta|lambda|mu|sigma|"
    "pi|omega|cdot|times|div|pm|leq|geq|neq|le|ge|ne|approx|infty|rightarrow|leftarrow|Rightarrow|to|"
    "in|notin|subset|subseteq|cup|cap|forall|exists|land|lor|neg|text|textbf|textit|mathrm|mathbf|"
    "mathbb|mathcal|emph|begin|end|left|right|over|binom|hat|bar|vec|dots|ldots|cdots|quad|qquad"
)
#: Template placeholders such as ``[[name:value]]``: hosts may substitute them when rendering, so generated
#: text must not contain them. A word and a colon are required, so ``[[1, 2], [3, 4]]`` is not one.
PLACEHOLDER_PATTERN = re.compile(r"\[\[\s*[A-Za-z][\w-]*\s*:[^\[\]\n]*\]\]")
MARKUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Markdown code fence", re.compile(r"```")),
    ("Markdown inline code", re.compile(r"`[^`\n]+`")),
    ("Markdown bold", re.compile(r"(?<![\w*])\*\*(?=\S)[^*\n]+(?<=\S)\*\*(?![\w*])"
                                 r"|(?<![\w_])__(?=\S)[^_\n]+(?<=\S)__(?![\w_])")),
    ("Markdown heading", re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+\S")),
    ("Markdown link or image", re.compile(r"!?\[[^\]\n]+\]\([^)\s]+\)")),
    ("Markdown table rule", re.compile(r"(?m)^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*\|[ \t]*:?-{3,}")),
    ("HTML tag", re.compile(
        rf"</?(?:{_HTML_TAGS})(?:\s+[A-Za-z_:][-\w:.]*\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*/?>", re.IGNORECASE)),
    ("HTML entity", re.compile(r"&(?:nbsp|lt|gt|amp|quot|apos|#\d{1,6}|#x[0-9a-fA-F]{1,6});")),
    ("LaTeX command", re.compile(rf"\\(?:{_LATEX_COMMANDS})(?![A-Za-z])")),
    ("LaTeX math delimiter", re.compile(r"\$\$|\\\(|\\\)|\\\[|\\\]|\$(?=\S)[^$\n]*[\\^_{}][^$\n]*(?<=\S)\$")),
    ("Template placeholder", PLACEHOLDER_PATTERN),
)


def find_markup(text: str) -> list[str]:
    """Names of the markup kinds found in ``text`` (empty when it is plain text)."""
    return [name for name, pattern in MARKUP_PATTERNS if pattern.search(text)]


def find_placeholders(text: str) -> list[str]:
    """The template placeholders in ``text`` (``[[name:value]]``), in order."""
    return PLACEHOLDER_PATTERN.findall(text)


def strip_placeholders(text: str) -> str:
    """``text`` without template placeholders, for embedding and similarity (the stored text keeps them)."""
    stripped = PLACEHOLDER_PATTERN.sub(" ", text)
    return "\n".join(re.sub(r"[ \t]{2,}", " ", line).strip() for line in stripped.splitlines()).strip()


def _require_plain_text(value: str) -> str:
    found = find_markup(value)
    if found:
        raise ValueError(
            "must be plain text (no Markdown, HTML or LaTeX); found: " + ", ".join(found))
    return value


def _plain(min_length: int = 0, max_length: int | None = None) -> Any:
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length),
        AfterValidator(_require_plain_text),
    ]


# --------------------------------------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------------------------------------


class QuestionType(StrEnum):
    Mcq = "Mcq"
    TrueFalse = "TrueFalse"
    FreeForm = "FreeForm"


class Difficulty(StrEnum):
    Easy = "Easy"
    Medium = "Medium"
    Hard = "Hard"


class ExamType(StrEnum):
    Quiz = "Quiz"
    Midterm = "Midterm"
    Final = "Final"


class DocumentKind(StrEnum):
    Lecture = "Lecture"
    Notes = "Notes"
    Syllabus = "Syllabus"
    Other = "Other"


class QuestionSetKind(StrEnum):
    Bank = "Bank"
    PastExam = "PastExam"


class ReuseMode(StrEnum):
    NewOnly = "NewOnly"
    AllowBankReuse = "AllowBankReuse"


class GenerationStatus(StrEnum):
    Running = "Running"
    Completed = "Completed"
    NeedsClarification = "NeedsClarification"
    Rejected = "Rejected"
    Failed = "Failed"


class SourceKind(StrEnum):
    Lecture = "Lecture"
    Bank = "Bank"
    PastExam = "PastExam"


class NoveltyVerdict(StrEnum):
    Ok = "Ok"
    Similar = "Similar"
    TooSimilar = "TooSimilar"


class BloomLevel(StrEnum):
    Remember = "Remember"
    Understand = "Understand"
    Apply = "Apply"
    Analyze = "Analyze"
    Evaluate = "Evaluate"
    Create = "Create"


class IssueSeverity(StrEnum):
    Info = "Info"
    Warning = "Warning"
    Error = "Error"


class IssueCategory(StrEnum):
    Accuracy = "Accuracy"
    Ambiguity = "Ambiguity"
    Grounding = "Grounding"
    Novelty = "Novelty"
    Difficulty = "Difficulty"
    Blueprint = "Blueprint"
    Format = "Format"
    Fairness = "Fairness"


class AgentName(StrEnum):
    RequestAnalyst = "RequestAnalyst"
    ExamPlanner = "ExamPlanner"
    QuestionAuthor = "QuestionAuthor"
    QualityReviewer = "QualityReviewer"


class IndexStatus(StrEnum):
    Ready = "Ready"
    Empty = "Empty"
    ModelMismatch = "ModelMismatch"


# --------------------------------------------------------------------------------------------------
# Ingestion: courses, documents, question sets
# --------------------------------------------------------------------------------------------------


def _clean_units(units: list[str]) -> list[str]:
    """Strip, drop blanks and drop case-insensitive duplicates (first spelling wins)."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for unit in units:
        unit = unit.strip()
        if unit and unit.casefold() not in seen:
            seen.add(unit.casefold())
            cleaned.append(unit)
    return cleaned


class CourseUpsertRequest(WireModel):
    """Body of ``PUT /v1/courses/{courseId}``."""

    course_code: _text(1, 100)
    course_title: _text(1, 300)
    description: _text(0, 2000) | None = None
    units: Annotated[list[Annotated[str, StringConstraints(max_length=100)]],
                     Field(max_length=MAX_COURSE_UNITS)] = Field(default_factory=list)

    @field_validator("units")
    @classmethod
    def _units(cls, units: list[str]) -> list[str]:
        return _clean_units(units)


class Course(CourseUpsertRequest):
    """A course profile as stored."""

    course_id: ExternalId
    created_at: UtcDateTime
    updated_at: UtcDateTime


class CourseSummary(Course):
    """A course profile plus material counts (``GET /v1/courses/{courseId}``)."""

    document_count: int = Field(ge=0)
    lecture_chunk_count: int = Field(ge=0)
    question_set_count: int = Field(ge=0)
    bank_question_count: int = Field(ge=0)
    past_exam_question_count: int = Field(ge=0)


class DocumentUploadForm(WireModel):
    """The non-file fields of ``POST /v1/courses/{courseId}/documents`` (multipart/form-data)."""

    external_id: ExternalId
    kind: DocumentKind
    title: _text(1, 200)
    unit: _text(0, 100) | None = None

    @field_validator("unit")
    @classmethod
    def _blank_unit(cls, unit: str | None) -> str | None:
        return unit or None


ALLOWED_DOCUMENT_SUFFIXES = (".pdf", ".docx", ".pptx", ".md", ".txt")


class Document(WireModel):
    """An indexed lecture document."""

    external_id: ExternalId
    kind: DocumentKind
    title: str
    unit: str | None = None
    page_count: int = Field(ge=0)
    chunk_count: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
    indexed_at: UtcDateTime


class SourceOption(WireModel):
    """An option of an ingested question (same shape as a draft option, lenient limits)."""

    option_text: _text(0, 1000) = ""
    is_correct: bool = False
    order_index: int | None = Field(default=None, ge=0)


class SourceQuestion(WireModel):
    """A question pushed in a question set, or listed in ``alreadyOnExam``.

    Ingestion checks shape, ids, enums and lengths only. Real banks and past exams do not always follow
    the draft rules (an MCQ may have 2 options or several correct ones), so such questions are accepted
    and reported as warnings by ``draft_rule_warnings``.
    """

    external_id: ExternalId | None = None
    problem_number: int | None = Field(default=None, ge=0, le=10_000)
    problem_label: _text(0, 200) | None = None
    problem_intro: _text(0, 8000) | None = None
    question_text: _text(0, 4000) = ""
    question_type: QuestionType
    unit: _text(0, 100) | None = None
    difficulty: Difficulty | None = None
    correct_answer: _text(0, 2000) | None = None
    answer_format: _text(0, 4000) | None = None
    options: Annotated[list[SourceOption], Field(max_length=50)] = Field(default_factory=list)
    grade_weight: IngestedWeight | None = None
    has_figures: bool = False

    @field_validator("unit", "problem_label", "problem_intro", "correct_answer", "answer_format")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        return value or None

    def texts(self) -> list[str]:
        """Every text of the question: intro, question, answer, rubric and options."""
        return [t for t in (self.problem_intro, self.question_text, self.correct_answer, self.answer_format,
                            *(o.option_text for o in self.options)) if t]

    def has_placeholders(self) -> bool:
        return any(find_placeholders(t) for t in self.texts())

    @model_validator(mode="after")
    def _placeholders_need_figures(self) -> SourceQuestion:
        # A placeholder stands for content the text does not carry (such as an image), so the question
        # cannot stand alone: treat it like a figure question, which search and reuse leave out.
        if self.has_placeholders():
            self.has_figures = True
        return self


class SetQuestion(SourceQuestion):
    """A question inside a question set: ``externalId`` is required."""

    external_id: ExternalId


def draft_rule_warnings(question: SourceQuestion) -> list[str]:
    """How an ingested question departs from the draft rules. Informational only."""
    warnings: list[str] = []
    texts = [o.option_text for o in question.options]
    correct = sum(o.is_correct for o in question.options)
    if not question.question_text and not question.problem_intro:
        warnings.append("has no text")
    if question.has_placeholders():
        warnings.append("contains template placeholders; treated as a figure question")
    if question.question_type is QuestionType.Mcq:
        if not MCQ_MIN_OPTIONS <= len(texts) <= MCQ_MAX_OPTIONS:
            warnings.append(f"MCQ has {len(texts)} options")
        if correct == 0:
            warnings.append("MCQ has no correct option")
        elif correct > 1:
            warnings.append(f"MCQ has {correct} correct options")
    elif question.question_type is QuestionType.TrueFalse:
        if [t.strip().casefold() for t in texts] != [t.casefold() for t in TRUE_FALSE_TEXTS] or correct != 1:
            warnings.append("TrueFalse options are not the canonical True/False pair")
    elif question.question_type is QuestionType.FreeForm:
        if not question.correct_answer:
            warnings.append("FreeForm has no model answer")
    return warnings


class QuestionSetUpsertRequest(WireModel):
    """Body of ``PUT /v1/courses/{courseId}/question-sets/{externalId}``: a bank or a past exam.

    Questions are flat; problem grouping is repeated on each question. ``examType`` and ``heldOn``
    apply only to past exams and are dropped for banks.
    """

    kind: QuestionSetKind
    title: _text(1, 200)
    exam_type: ExamType | None = None
    held_on: date | None = None
    questions: Annotated[list[SetQuestion], Field(max_length=MAX_QUESTIONS_PER_SET)] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rules(self) -> QuestionSetUpsertRequest:
        if self.kind is QuestionSetKind.Bank:
            self.exam_type = None
            self.held_on = None
        seen: set[str] = set()
        duplicates: set[str] = set()
        for question in self.questions:
            if question.external_id in seen:
                duplicates.add(question.external_id)
            seen.add(question.external_id)
        if duplicates:
            raise ValueError("duplicate question externalId(s): " + ", ".join(sorted(duplicates)[:10]))
        return self


class QuestionSetSummary(WireModel):
    """An indexed question set."""

    external_id: ExternalId
    kind: QuestionSetKind
    title: str
    exam_type: ExamType | None = None
    held_on: date | None = None
    question_count: int = Field(ge=0)
    figure_question_count: int = Field(ge=0)
    units: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    indexed_at: UtcDateTime


# --------------------------------------------------------------------------------------------------
# Generation request
# --------------------------------------------------------------------------------------------------


class QuestionMix(WireModel):
    """Target question counts per type. Omitted on the request: the planner decides."""

    mcq: int = Field(default=0, ge=0, le=MAX_QUESTIONS_PER_DRAFT)
    true_false: int = Field(default=0, ge=0, le=MAX_QUESTIONS_PER_DRAFT)
    free_form: int = Field(default=0, ge=0, le=MAX_QUESTIONS_PER_DRAFT)

    @property
    def total(self) -> int:
        return self.mcq + self.true_false + self.free_form

    @model_validator(mode="after")
    def _total(self) -> QuestionMix:
        if self.total > MAX_QUESTIONS_PER_DRAFT:
            raise ValueError(f"question counts add up to {self.total}; the maximum is {MAX_QUESTIONS_PER_DRAFT}")
        return self


class DifficultyMix(WireModel):
    """Target difficulty fractions, summing to 1 (within 0.01)."""

    easy: Fraction = 0.0
    medium: Fraction = 0.0
    hard: Fraction = 0.0

    @model_validator(mode="after")
    def _sum(self) -> DifficultyMix:
        total = self.easy + self.medium + self.hard
        if abs(total - 1) > 0.01 + 1e-9:
            raise ValueError(f"difficulty fractions must sum to 1 (got {total:.3f})")
        return self


class SourceSelection(WireModel):
    """Which course material the agents may search. ``check_novelty`` ignores these toggles."""

    use_lectures: bool = True
    use_banks: bool = True
    use_past_exams: bool = True
    document_ids: Annotated[list[ExternalId], Field(max_length=1000)] = Field(default_factory=list)
    question_set_ids: Annotated[list[ExternalId], Field(max_length=1000)] = Field(default_factory=list)

    @field_validator("document_ids", "question_set_ids")
    @classmethod
    def _dedupe(cls, ids: list[str]) -> list[str]:
        return list(dict.fromkeys(ids))


class GenerationRequest(WireModel):
    """Body of ``POST /v1/generations``."""

    course_id: ExternalId
    exam_title: _text(0, 200) | None = None
    exam_type: ExamType
    duration_minutes: Minutes
    total_marks: TotalMarks
    problem_count: int | None = Field(default=None, ge=1, le=MAX_PROBLEMS)
    question_mix: QuestionMix | None = None
    difficulty_mix: DifficultyMix | None = None
    units: Annotated[list[Annotated[str, StringConstraints(max_length=100)]],
                     Field(max_length=MAX_COURSE_UNITS)] = Field(default_factory=list)
    instructions: _text(0, 2000) = ""
    sources: SourceSelection = Field(default_factory=SourceSelection)
    reuse_mode: ReuseMode = ReuseMode.NewOnly
    allow_multiple_correct: bool = False
    already_on_exam: Annotated[list[SourceQuestion], Field(max_length=500)] = Field(default_factory=list)
    language: Annotated[str, StringConstraints(pattern=LANGUAGE_PATTERN)] = "en"
    requested_by: _text(0, 200) | None = None

    @field_validator("exam_title")
    @classmethod
    def _blank_title(cls, title: str | None) -> str | None:
        return title or None

    @field_validator("units")
    @classmethod
    def _units(cls, units: list[str]) -> list[str]:
        return _clean_units(units)


class FeedbackRequest(WireModel):
    """Body of ``POST /v1/generations/{generationId}/feedback``."""

    message: _text(1, 2000)


# --------------------------------------------------------------------------------------------------
# The draft
# --------------------------------------------------------------------------------------------------


class DraftContext(TypedDict, total=False):
    """Validation context for request-dependent draft rules. Every key is optional."""

    request: GenerationRequest           # allowMultipleCorrect, reuseMode, examType, duration, totalMarks
    bank_questions: dict[str, str]       # Bank question externalId -> questionText (verbatim reuse check)
    known_chunk_ids: set[str]            # every citation chunkId must be in this set


def _context(info: ValidationInfo) -> DraftContext:
    return info.context if isinstance(info.context, dict) else {}


class DraftOption(WireModel):
    option_text: _plain(1, 1000)
    is_correct: bool
    order_index: int = Field(ge=0)


class FreeFormOptions(WireModel):
    answer_space_lines: int = Field(ge=ANSWER_SPACE_LINES_MIN, le=ANSWER_SPACE_LINES_MAX)


class Citation(WireModel):
    """Where a question is grounded. Lecture chunks look like ``lec-05#0012``; bank and past-exam
    questions are cited as ``{setId}#{questionId}`` with ``sourceId`` = the question's externalId."""

    source_kind: SourceKind
    source_id: ExternalId
    title: str = Field(max_length=200)
    location: str | None = Field(default=None, max_length=100)
    chunk_id: ChunkId


class Novelty(WireModel):
    """Closest bank or past-exam question. The closest-source fields are null when the course has
    no question sets. Near-copies of ``alreadyOnExam`` or same-draft questions are report issues."""

    max_similarity: float = Field(ge=0, le=1)
    verdict: NoveltyVerdict
    closest_source_kind: SourceKind | None = None
    closest_source_id: ExternalId | None = None
    closest_source_title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _closest_all_or_none(self) -> Novelty:
        present = [self.closest_source_kind is not None, self.closest_source_id is not None,
                   self.closest_source_title is not None]
        if any(present) and not all(present):
            raise ValueError("closestSourceKind, closestSourceId and closestSourceTitle are set together")
        return self


class DraftQuestion(WireModel):
    key: str
    question_text: _plain(1, 4000)
    question_type: QuestionType
    unit: _plain(1, 100)
    difficulty: Difficulty
    bloom_level: BloomLevel
    grade_weight: GradeWeight
    estimated_minutes: Minutes
    correct_answer: _plain(0, 2000)
    answer_format: _plain(0, 4000) | None = None
    options: list[DraftOption] = Field(default_factory=list)
    free_form_options: FreeFormOptions | None = None
    source_question_id: ExternalId | None = None
    rationale: _plain(0, 2000) | None = None
    citations: list[Citation] = Field(default_factory=list)
    novelty: Novelty | None = None

    @model_validator(mode="after")
    def _rules(self, info: ValidationInfo) -> DraftQuestion:
        ctx = _context(info)
        request = ctx.get("request")
        where = f"question {self.key}"
        errors: list[str] = []

        if self.question_type is QuestionType.FreeForm:
            if self.options:
                errors.append("FreeForm questions have no options")
            if not self.correct_answer:
                errors.append("FreeForm questions need correctAnswer (the model answer)")
            if not self.answer_format:
                errors.append("FreeForm questions need answerFormat (the marking rubric)")
        else:
            if self.correct_answer != "":
                errors.append(f'{self.question_type} questions have correctAnswer "" (the key is in options)')
            if self.answer_format is not None:
                errors.append(f"{self.question_type} questions have answerFormat null")
            if self.free_form_options is not None:
                errors.append(f"{self.question_type} questions have freeFormOptions null")
            if [o.order_index for o in self.options] != list(range(len(self.options))):
                errors.append("option orderIndex must be 0..n-1 in order")
            correct = sum(o.is_correct for o in self.options)

            if self.question_type is QuestionType.TrueFalse:
                if [o.option_text for o in self.options] != list(TRUE_FALSE_TEXTS) or correct != 1:
                    errors.append('TrueFalse options are exactly "True", "False" with one correct')
            else:  # Mcq
                count = len(self.options)
                if not MCQ_MIN_OPTIONS <= count <= MCQ_MAX_OPTIONS:
                    errors.append(f"MCQ needs {MCQ_MIN_OPTIONS}-{MCQ_MAX_OPTIONS} options, got {count}")
                normalized = [" ".join(o.option_text.casefold().split()) for o in self.options]
                if len(set(normalized)) != len(normalized):
                    errors.append("MCQ option texts must be distinct")
                if request is not None and not request.allow_multiple_correct:
                    if correct != 1:
                        errors.append(f"MCQ needs exactly one correct option, got {correct}")
                elif correct < 1:
                    errors.append("MCQ needs at least one correct option")

        if not self.citations and self.source_question_id is None:
            errors.append("needs at least one citation unless sourceQuestionId is set")
        known = ctx.get("known_chunk_ids")
        if known is not None:
            unknown = [c.chunk_id for c in self.citations if c.chunk_id not in known]
            if unknown:
                errors.append("citation chunkId(s) not in the index: " + ", ".join(unknown))

        if self.source_question_id is not None:
            if request is not None and request.reuse_mode != ReuseMode.AllowBankReuse:
                errors.append("sourceQuestionId is only allowed with reuseMode AllowBankReuse")
            bank = ctx.get("bank_questions")
            if bank is not None:
                if self.source_question_id not in bank:
                    errors.append("sourceQuestionId must be the externalId of a Bank question")
                elif bank[self.source_question_id].strip() != self.question_text:
                    errors.append("a reused bank question's text must equal the bank question verbatim")

        if errors:
            raise ValueError(f"{where}: " + "; ".join(errors))
        return self


class DraftProblem(WireModel):
    key: str
    problem_number: int = Field(ge=1, le=MAX_PROBLEMS)
    problem_label: _plain(1, 200)
    problem_intro: _plain(0, 8000) = ""
    estimated_minutes: Minutes
    questions: Annotated[list[DraftQuestion], Field(min_length=1, max_length=MAX_QUESTIONS_PER_PROBLEM)]


class ExamDraft(WireModel):
    """The generated exam. A draft for instructor review; it contains answer keys."""

    exam_title: _plain(1, 200)
    exam_type: ExamType
    duration_minutes: Minutes
    total_marks: TotalMarks
    student_instructions: _plain(0, 4000) | None = None
    problems: Annotated[list[DraftProblem], Field(min_length=1, max_length=MAX_PROBLEMS)]
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rules(self, info: ValidationInfo) -> ExamDraft:
        errors: list[str] = []
        for n, problem in enumerate(self.problems, start=1):
            if problem.problem_number != n or problem.key != f"p{n}":
                errors.append(f"problem {n} must have problemNumber {n} and key p{n}")
            for m, question in enumerate(problem.questions, start=1):
                if question.key != f"p{n}q{m}":
                    errors.append(f"question {m} of problem {n} must have key p{n}q{m} (got {question.key})")

        total_questions = sum(len(p.questions) for p in self.problems)
        if total_questions > MAX_QUESTIONS_PER_DRAFT:
            errors.append(f"{total_questions} questions; the maximum is {MAX_QUESTIONS_PER_DRAFT}")

        marks = sum(to_cents(q.grade_weight) for p in self.problems for q in p.questions)
        if marks != to_cents(self.total_marks):
            errors.append(f"gradeWeights sum to {marks / 100:g}, not totalMarks {self.total_marks:g}")

        request = _context(info).get("request")
        if request is not None:
            if self.exam_type != request.exam_type:
                errors.append("examType differs from the request")
            if self.duration_minutes != request.duration_minutes:
                errors.append("durationMinutes differs from the request")
            if to_cents(self.total_marks) != to_cents(request.total_marks):
                errors.append("totalMarks differs from the request")

        if errors:
            raise ValueError("; ".join(errors))
        return self

    def questions(self) -> list[DraftQuestion]:
        return [q for p in self.problems for q in p.questions]


# --------------------------------------------------------------------------------------------------
# Quality report, progress, usage, generation
# --------------------------------------------------------------------------------------------------


class BlueprintCounts(WireModel):
    """Question counts per type and difficulty fractions. Null where the request did not ask."""

    mcq: int | None = Field(default=None, ge=0)
    true_false: int | None = Field(default=None, ge=0)
    free_form: int | None = Field(default=None, ge=0)
    easy: Fraction | None = None
    medium: Fraction | None = None
    hard: Fraction | None = None


class BlueprintAdherence(WireModel):
    requested: BlueprintCounts
    actual: BlueprintCounts


class ReportIssue(WireModel):
    problem_key: str | None = None
    question_key: str | None = None
    severity: IssueSeverity
    category: IssueCategory
    message: str = Field(min_length=1, max_length=2000)


class QualityReport(WireModel):
    approved: bool
    overall_score: int = Field(ge=0, le=100)
    revision_rounds: int = Field(ge=0)
    blueprint_adherence: BlueprintAdherence
    issues: list[ReportIssue] = Field(default_factory=list)


class Progress(WireModel):
    current_step: str | None = None
    completed_steps: list[str] = Field(default_factory=list)
    revision_round: int = Field(default=0, ge=0)
    problems_done: int = Field(default=0, ge=0)
    problems_total: int = Field(default=0, ge=0)


class Clarification(WireModel):
    questions: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=1000)]],
                         Field(min_length=1, max_length=10)]


class Rejection(WireModel):
    reason: str = Field(min_length=1, max_length=2000)


class Usage(WireModel):
    llm_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0.0, ge=0)


class Generation(WireModel):
    """Response of ``POST /v1/generations``, ``GET /v1/generations/{id}`` and the feedback endpoint.

    ``draft`` and ``report`` are present only when Completed, and are kept from the previous turn while
    a revision is Running. ``clarification``, ``rejection`` and ``error`` belong to their own status.
    """

    contract_version: Literal["1.0"] = CONTRACT_VERSION
    generation_id: GenerationId
    course_id: ExternalId
    status: GenerationStatus
    turn: int = Field(ge=0)
    draft_version: int = Field(ge=0)
    progress: Progress = Field(default_factory=Progress)
    clarification: Clarification | None = None
    rejection: Rejection | None = None
    error: str | None = Field(default=None, max_length=2000)
    draft: ExamDraft | None = None
    report: QualityReport | None = None
    usage: Usage = Field(default_factory=Usage)
    created_at: UtcDateTime
    updated_at: UtcDateTime

    @model_validator(mode="after")
    def _status_fields(self) -> Generation:
        status = self.status
        expected = {
            "clarification": status is GenerationStatus.NeedsClarification,
            "rejection": status is GenerationStatus.Rejected,
            "error": status is GenerationStatus.Failed,
        }
        for name, wanted in expected.items():
            present = getattr(self, name) is not None
            if present != wanted:
                verb = "required" if wanted else "not allowed"
                raise ValueError(f"{to_camel(name)} is {verb} when status is {status}")
        has_draft, has_report = self.draft is not None, self.report is not None
        if has_draft != has_report:
            raise ValueError("draft and report are present together")
        if status is GenerationStatus.Completed and not has_draft:
            raise ValueError("draft and report are required when status is Completed")
        if has_draft and status not in (GenerationStatus.Completed, GenerationStatus.Running):
            raise ValueError(f"draft and report are not allowed when status is {status}")
        return self


# --------------------------------------------------------------------------------------------------
# Other responses
# --------------------------------------------------------------------------------------------------


class Health(WireModel):
    """``GET /health`` (no auth)."""

    status: Literal["ok"] = "ok"
    version: str
    contract_version: Literal["1.0"] = CONTRACT_VERSION
    llm_provider: str
    llm_model: str
    embeddings_provider: str
    embeddings_model: str
    index_status: IndexStatus
    course_count: int = Field(ge=0)


class TracedToolCall(WireModel):
    id: str
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class TracedMessage(WireModel):
    """One LangChain message. ``type`` is the message class name."""

    type: Literal["SystemMessage", "HumanMessage", "AIMessage", "ToolMessage"]
    node: str | None = None
    content: str = ""
    tool_calls: list[TracedToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    status: Literal["success", "error"] | None = None


class AgentTrace(WireModel):
    agent: AgentName
    messages: list[TracedMessage] = Field(default_factory=list)


class MessageTrace(WireModel):
    """``GET /v1/generations/{id}/messages``: the message trace grouped by agent (debug/demo)."""

    generation_id: GenerationId
    turn: int = Field(ge=0)
    agents: list[AgentTrace] = Field(default_factory=list)


class ProblemDetails(WireModel):
    """Error body (``application/problem+json``, RFC 9457)."""

    type: str = "about:blank"
    title: str
    status: int = Field(ge=400, le=599)
    detail: str | None = None
    errors: dict[str, list[str]] | None = None


# --------------------------------------------------------------------------------------------------
# JSON Schema export and fixture registry
# --------------------------------------------------------------------------------------------------

#: Top-level models by file-name prefix. Request bodies use the "validation" schema, responses the
#: "serialization" one. Fixtures in contract/examples/ are named ``<prefix>[.<variant>].json``.
CONTRACT_MODELS: dict[str, tuple[type[WireModel], Literal["validation", "serialization"]]] = {
    "course-upsert-request": (CourseUpsertRequest, "validation"),
    "course": (Course, "serialization"),
    "course-summary": (CourseSummary, "serialization"),
    "document-upload-form": (DocumentUploadForm, "validation"),
    "document": (Document, "serialization"),
    "question-set-upsert-request": (QuestionSetUpsertRequest, "validation"),
    "question-set-summary": (QuestionSetSummary, "serialization"),
    "generation-request": (GenerationRequest, "validation"),
    "feedback-request": (FeedbackRequest, "validation"),
    "generation": (Generation, "serialization"),
    "exam-draft": (ExamDraft, "serialization"),
    "message-trace": (MessageTrace, "serialization"),
    "health": (Health, "serialization"),
    "problem-details": (ProblemDetails, "serialization"),
}


def model_for_example(path: Path) -> type[WireModel]:
    """The contract model a fixture file name refers to (``generation.completed.json`` -> Generation)."""
    prefix = path.name.split(".", 1)[0]
    if prefix not in CONTRACT_MODELS:
        raise KeyError(f"{path.name}: unknown fixture prefix {prefix!r}")
    return CONTRACT_MODELS[prefix][0]


def json_schemas() -> dict[str, dict[str, Any]]:
    """JSON Schema (draft 2020-12) for every top-level contract model, by file-name prefix."""
    schemas: dict[str, dict[str, Any]] = {}
    for prefix, (model, mode) in CONTRACT_MODELS.items():
        schema = model.model_json_schema(by_alias=True, mode=mode)
        schemas[prefix] = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$comment": f"examgen contract {CONTRACT_VERSION}. Generated by `python -m examgen export-schema`; "
                        "do not edit by hand.",
            **schema,
        }
    return schemas


def render_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def export_json_schemas(out_dir: Path) -> list[Path]:
    """Write ``<prefix>.schema.json`` files to ``out_dir``. Returns the paths written."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for prefix, schema in json_schemas().items():
        path = out_dir / f"{prefix}.schema.json"
        path.write_text(render_schema(schema), encoding="utf-8", newline="\n")
        written.append(path)
    return written
