"""In-memory stand-ins used by the tests: embeddings, a knowledge base, a toolbox, and scripted chat models.

They implement the same interfaces as the real components, so the graph, runner and API can be tested
without Chroma, embeddings or an API key.
"""

from __future__ import annotations

import json
import math
import re
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from examgen.contract import (
    Course,
    CourseSummary,
    CourseUpsertRequest,
    Difficulty,
    Document,
    DocumentUploadForm,
    IndexStatus,
    NoveltyVerdict,
    QuestionSetKind,
    QuestionSetSummary,
    QuestionSetUpsertRequest,
    QuestionType,
    SourceKind,
    draft_rule_warnings,
    utc_now,
)
from examgen.ports import ChunkMatch, CourseNotFound, QuestionMatch, StoredQuestion, source_question_text
from examgen.tools.base import (
    TOOL_CALCULATE,
    TOOL_CHECK_NOVELTY,
    TOOL_COURSE_CATALOG,
    TOOL_SEARCH_LECTURES,
    TOOL_SEARCH_QUESTION_BANK,
    CalcResult,
    CourseCatalog,
    LectureHit,
    NoveltyItem,
    NoveltyMatch,
    QuestionHit,
    ToolContext,
    UnitCoverage,
    to_tool_json,
)

UNITS = ["ER Modeling", "Relational Model & Keys", "SQL Basics", "SQL Joins & Aggregation",
         "Normalization", "Transactions & Concurrency"]


# --------------------------------------------------------------------------------------------------
# Embeddings and knowledge base
# --------------------------------------------------------------------------------------------------


class HashEmbeddings(Embeddings):
    """Deterministic bag-of-words embeddings: no model download, same vectors in every process.

    Each lower-cased word is hashed (CRC32) into one of ``dim`` buckets and the vector is L2-normalized, so the
    cosine similarity of two texts grows with the words they share. Good enough to test filtering, scoping
    and ranking by shared vocabulary; not a stand-in for semantic similarity.
    """

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for word in re.findall(r"\w+", text.casefold()):
            vector[zlib.crc32(word.encode("utf-8")) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity, clamped to 0..1 like the knowledge base's similarities."""
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return max(0.0, min(1.0, dot / norm)) if norm else 0.0


FAKE_CHUNK_CHARS = 1000


class FakeKnowledgeBase:
    """Implements ``examgen.ports.KnowledgeBase`` in memory.

    Markdown and text uploads are cut into 1000-character chunks that ``search_chunks`` ranks with
    ``HashEmbeddings``; other file types get no text (as if scanned). No MMR and no persistence.
    """

    def __init__(self, embeddings: Embeddings | None = None) -> None:
        self.embeddings = embeddings or HashEmbeddings()
        self.courses: dict[str, Course] = {}
        self.documents: dict[str, dict[str, Document]] = {}
        self.chunks: dict[str, dict[str, list[ChunkMatch]]] = {}
        self.sets: dict[str, dict[str, tuple[QuestionSetUpsertRequest, QuestionSetSummary]]] = {}

    def _require(self, course_id: str) -> None:
        if course_id not in self.courses:
            raise CourseNotFound(course_id)

    # --- courses ---------------------------------------------------------------------------------
    def get_course(self, course_id: str) -> Course | None:
        return self.courses.get(course_id)

    def upsert_course(self, course_id: str, body: CourseUpsertRequest) -> Course:
        now = utc_now()
        old = self.courses.get(course_id)
        course = Course(course_id=course_id, created_at=old.created_at if old else now, updated_at=now,
                        **body.model_dump(by_alias=False))
        self.courses[course_id] = course
        self.documents.setdefault(course_id, {})
        self.chunks.setdefault(course_id, {})
        self.sets.setdefault(course_id, {})
        return course

    def delete_course(self, course_id: str) -> bool:
        existed = self.courses.pop(course_id, None) is not None
        self.documents.pop(course_id, None)
        self.chunks.pop(course_id, None)
        self.sets.pop(course_id, None)
        return existed

    def course_summary(self, course_id: str) -> CourseSummary | None:
        course = self.courses.get(course_id)
        if course is None:
            return None
        sets = [body for body, _ in self.sets[course_id].values()]
        return CourseSummary(
            **course.model_dump(by_alias=False),
            document_count=len(self.documents[course_id]),
            lecture_chunk_count=sum(d.chunk_count for d in self.documents[course_id].values()),
            question_set_count=len(sets),
            bank_question_count=sum(len(s.questions) for s in sets if s.kind == QuestionSetKind.Bank),
            past_exam_question_count=sum(len(s.questions) for s in sets if s.kind == QuestionSetKind.PastExam),
        )

    def course_count(self) -> int:
        return len(self.courses)

    def index_status(self) -> IndexStatus:
        return IndexStatus.Ready if self.courses else IndexStatus.Empty

    # --- lecture documents -----------------------------------------------------------------------
    def add_document(self, course_id: str, form: DocumentUploadForm, filename: str, data: bytes) -> Document:
        self._require(course_id)
        text = ""
        if filename.lower().endswith((".md", ".txt")):
            text = " ".join(data.decode("utf-8", errors="replace").split())
        pieces = [text[i:i + FAKE_CHUNK_CHARS] for i in range(0, len(text), FAKE_CHUNK_CHARS)]
        self.chunks[course_id][form.external_id] = [
            ChunkMatch(chunk_id=f"{form.external_id}#{i:04d}", document_id=form.external_id, title=form.title,
                       location=None, unit=form.unit, text=piece, similarity=0.0)
            for i, piece in enumerate(pieces)]
        doc = Document(external_id=form.external_id, kind=form.kind, title=form.title, unit=form.unit,
                       page_count=1, chunk_count=len(pieces),
                       warnings=[] if pieces else ["No extractable text (scanned?)"], indexed_at=utc_now())
        self.documents[course_id][form.external_id] = doc
        return doc

    def list_documents(self, course_id: str) -> list[Document]:
        self._require(course_id)
        return [self.documents[course_id][k] for k in sorted(self.documents[course_id])]

    def delete_document(self, course_id: str, external_id: str) -> bool:
        self.chunks.get(course_id, {}).pop(external_id, None)
        return self.documents.get(course_id, {}).pop(external_id, None) is not None

    # --- question sets ---------------------------------------------------------------------------
    def put_question_set(self, course_id: str, set_id: str, body: QuestionSetUpsertRequest) -> QuestionSetSummary:
        self._require(course_id)
        warnings = [f"{q.external_id}: {w}" for q in body.questions for w in draft_rule_warnings(q)]
        summary = QuestionSetSummary(
            external_id=set_id, kind=body.kind, title=body.title, exam_type=body.exam_type, held_on=body.held_on,
            question_count=len(body.questions), figure_question_count=sum(q.has_figures for q in body.questions),
            units=sorted({q.unit for q in body.questions if q.unit}), warnings=warnings, indexed_at=utc_now())
        self.sets[course_id][set_id] = (body, summary)
        return summary

    def list_question_sets(self, course_id: str) -> list[QuestionSetSummary]:
        self._require(course_id)
        return [self.sets[course_id][k][1] for k in sorted(self.sets[course_id])]

    def delete_question_set(self, course_id: str, set_id: str) -> bool:
        return self.sets.get(course_id, {}).pop(set_id, None) is not None

    def get_questions(self, course_id: str, question_ids: list[str]) -> dict[str, StoredQuestion]:
        return {s.question.external_id: s for s in self.list_questions(course_id)
                if s.question.external_id in question_ids}

    def list_questions(self, course_id: str) -> list[StoredQuestion]:
        sets = self.sets.get(course_id, {})
        return [StoredQuestion(set_id, body.kind, body.title, q)
                for set_id in sorted(sets) for body in [sets[set_id][0]] for q in body.questions]

    # --- search ----------------------------------------------------------------------------------
    def search_chunks(self, course_id: str, query: str, *, k: int = 4, unit: str | None = None,
                      document_ids: Sequence[str] | None = None) -> list[ChunkMatch]:
        candidates = [c for doc_id, chunks in self.chunks.get(course_id, {}).items()
                      if document_ids is None or doc_id in document_ids
                      for c in chunks if unit is None or c.unit == unit]
        if not candidates:
            return []
        vectors = self.embeddings.embed_documents([c.text for c in candidates])
        q = self.embeddings.embed_query(query)
        scored = [ChunkMatch(**{**c.__dict__, "similarity": cosine(q, v)}) for c, v in zip(candidates, vectors)]
        return sorted(scored, key=lambda c: (-c.similarity, c.chunk_id))[:k]

    def search_questions(self, course_id: str, query: str, *, k: int = 5,
                         kinds: Sequence[QuestionSetKind] | None = None, set_ids: Sequence[str] | None = None,
                         unit: str | None = None, question_type: QuestionType | None = None,
                         difficulty: Difficulty | None = None) -> list[QuestionMatch]:
        candidates = [s for s in self.list_questions(course_id)
                      if not s.question.has_figures
                      and (kinds is None or s.set_kind in kinds)
                      and (set_ids is None or s.set_id in set_ids)
                      and (unit is None or s.question.unit == unit)
                      and (question_type is None or s.question.question_type == question_type)
                      and (difficulty is None or s.question.difficulty == difficulty)]
        if not candidates:
            return []
        vectors = self.embeddings.embed_documents([source_question_text(s.question) for s in candidates])
        q = self.embeddings.embed_query(query)
        scored = [QuestionMatch(stored=s, similarity=cosine(q, v)) for s, v in zip(candidates, vectors)]
        return sorted(scored, key=lambda m: (-m.similarity, m.stored.set_id, m.stored.question.external_id))[:k]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return self.embeddings.embed_documents(list(texts))


def seeded_kb(course_id: str = "db101") -> FakeKnowledgeBase:
    """A knowledge base with the DB101 profile, two lectures, a bank and a past exam."""
    kb = FakeKnowledgeBase()
    kb.upsert_course(course_id, CourseUpsertRequest(course_code="DB101", course_title="Introduction to Databases",
                                                    units=UNITS))
    for ext, title, unit in [("lec-04", "Lecture 4 — Joins", "SQL Joins & Aggregation"),
                             ("lec-05", "Lecture 5 — Normalization", "Normalization")]:
        kb.add_document(course_id, DocumentUploadForm(external_id=ext, kind="Lecture", title=title, unit=unit),
                        f"{ext}.md", b"x" * 5000)
    kb.put_question_set(course_id, "db101-bank", QuestionSetUpsertRequest.model_validate({
        "kind": "Bank", "title": "DB101 Bank", "questions": [
            {"externalId": "b-0102", "questionType": "TrueFalse", "unit": "SQL Joins & Aggregation",
             "questionText": "An INNER JOIN returns rows from the left table that have no match in the right table.",
             "options": [{"optionText": "True", "isCorrect": False}, {"optionText": "False", "isCorrect": True}]},
        ]}))
    kb.put_question_set(course_id, "midterm-fall-2025", QuestionSetUpsertRequest.model_validate({
        "kind": "PastExam", "title": "Midterm — Fall 2025", "examType": "Midterm", "questions": [
            {"externalId": "q-1042", "questionType": "FreeForm", "unit": "Normalization",
             "questionText": "Decompose R(A, B, C) with A → B into BCNF."},
        ]}))
    return kb


# --------------------------------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------------------------------

LECTURE_HITS = [
    LectureHit(chunk_id="lec-05#0012", document_id="lec-05", title="Lecture 5 — Normalization", location="p. 6",
               unit="Normalization", text="A relation is in 2NF when no non-prime attribute depends on part of a key."),
    LectureHit(chunk_id="lec-05#0019", document_id="lec-05", title="Lecture 5 — Normalization", location="p. 9",
               unit="Normalization", text="3NF synthesis: one relation per FD of a minimal cover, plus a key."),
    LectureHit(chunk_id="lec-04#0008", document_id="lec-04", title="Lecture 4 — Joins", location="slide 7",
               unit="SQL Joins & Aggregation", text="A LEFT OUTER JOIN keeps every row of the left table."),
]
QUESTION_HITS = [
    QuestionHit(question_id="b-0102", set_id="db101-bank", set_title="DB101 Bank", set_kind="Bank",
                unit="SQL Joins & Aggregation", difficulty="Easy", question_type="TrueFalse",
                question_text="An INNER JOIN returns rows from the left table that have no match in the right table.",
                options=[{"text": "True", "isCorrect": False}, {"text": "False", "isCorrect": True}]),
    QuestionHit(question_id="q-1042", set_id="midterm-fall-2025", set_title="Midterm — Fall 2025",
                set_kind="PastExam", exam_type="Midterm", unit="Normalization", difficulty="Medium",
                question_type="FreeForm", question_text="Decompose R(A, B, C) with A → B into BCNF."),
]

#: A draft text containing this marker is reported TooSimilar to past-exam question q-1042.
COPY_MARKER = "Decompose R(A, B, C) with A → B into BCNF"


class _Query(BaseModel):
    query: str
    unit: str | None = None
    k: int = Field(default=4, ge=1, le=8)


class _BankQuery(_Query):
    kind: str | None = None
    question_type: str | None = None
    difficulty: str | None = None


class _NoveltyArgs(BaseModel):
    items: list[NoveltyItem]


class _CalcArgs(BaseModel):
    expression: str = Field(max_length=200)


@dataclass
class FakeToolbox:
    """Deterministic tools. ``calls`` records (tool name, args) for every invocation."""

    lecture_hits: list[LectureHit] = field(default_factory=lambda: list(LECTURE_HITS))
    question_hits: list[QuestionHit] = field(default_factory=lambda: list(QUESTION_HITS))
    fail: set[str] = field(default_factory=set)        # tool names that raise
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def factory(self, ctx: ToolContext) -> dict[str, BaseTool]:
        def record(name: str, args: dict[str, Any]) -> None:
            self.calls.append((name, args))
            if name in self.fail:
                raise RuntimeError(f"{name} is broken")

        def search_lectures(query: str, unit: str | None = None, k: int = 4) -> str:
            record(TOOL_SEARCH_LECTURES, {"query": query, "unit": unit, "k": k})
            if not ctx.sources.use_lectures:
                return "[]"
            hits = [h for h in self.lecture_hits if unit is None or h.unit == unit] or self.lecture_hits
            return to_tool_json(hits[:k])

        def search_question_bank(query: str, unit: str | None = None, k: int = 4, kind: str | None = None,
                                 question_type: str | None = None, difficulty: str | None = None) -> str:
            record(TOOL_SEARCH_QUESTION_BANK, {"query": query, "kind": kind})
            return to_tool_json([h for h in self.question_hits if kind is None or h.set_kind == kind][:k])

        def course_catalog() -> str:
            record(TOOL_COURSE_CATALOG, {})
            return to_tool_json(CourseCatalog(
                course_code="DB101", course_title="Introduction to Databases", document_count=2,
                lecture_chunk_count=10, bank_question_count=1, past_exam_question_count=1,
                units=[UnitCoverage(unit=u, lecture_chunks=5 if u in ("Normalization", "SQL Joins & Aggregation")
                                    else 0) for u in UNITS]))

        def check_novelty(items: list[NoveltyItem]) -> str:
            record(TOOL_CHECK_NOVELTY, {"items": [i.key for i in items]})
            results = []
            for item in items:
                item = NoveltyItem.model_validate(item)
                if COPY_MARKER in item.text:
                    results.append(NoveltyMatch(
                        key=item.key, max_similarity=0.97, verdict=NoveltyVerdict.TooSimilar,
                        closest_source_kind=SourceKind.PastExam, closest_source_id="q-1042",
                        closest_source_title="Midterm — Fall 2025", closest_text=COPY_MARKER))
                else:
                    results.append(NoveltyMatch(
                        key=item.key, max_similarity=0.41, verdict=NoveltyVerdict.Ok,
                        closest_source_kind=SourceKind.Bank, closest_source_id="b-0102",
                        closest_source_title="DB101 Bank"))
            return to_tool_json(results, max_chars=100_000)

        def calculate(expression: str) -> str:
            record(TOOL_CALCULATE, {"expression": expression})
            if not re.fullmatch(r"[\d\s.+\-*/()]+", expression):
                return to_tool_json(CalcResult(expression=expression, error="unsupported expression"))
            return to_tool_json(CalcResult(expression=expression, result=float(eval(expression))))  # test fake only

        return {
            TOOL_SEARCH_LECTURES: StructuredTool.from_function(
                search_lectures, name=TOOL_SEARCH_LECTURES, description="Search lecture passages.",
                args_schema=_Query),
            TOOL_SEARCH_QUESTION_BANK: StructuredTool.from_function(
                search_question_bank, name=TOOL_SEARCH_QUESTION_BANK, description="Search bank and past questions.",
                args_schema=_BankQuery),
            TOOL_COURSE_CATALOG: StructuredTool.from_function(
                course_catalog, name=TOOL_COURSE_CATALOG, description="Course coverage."),
            TOOL_CHECK_NOVELTY: StructuredTool.from_function(
                check_novelty, name=TOOL_CHECK_NOVELTY, description="Novelty check.", args_schema=_NoveltyArgs),
            TOOL_CALCULATE: StructuredTool.from_function(
                calculate, name=TOOL_CALCULATE, description="Arithmetic.", args_schema=_CalcArgs),
        }


# --------------------------------------------------------------------------------------------------
# Scripted chat models
# --------------------------------------------------------------------------------------------------

Step = AIMessage | BaseModel | dict | Callable[[list[BaseMessage]], Any] | Exception


def tool_call(name: str, args: dict[str, Any], call_id: str | None = None) -> dict[str, Any]:
    return {"name": name, "args": args, "id": call_id or f"call_{name}_{abs(hash(json.dumps(args, sort_keys=True))) % 10_000}",
            "type": "tool_call"}


def ai_tools(*calls: dict[str, Any], text: str = "") -> AIMessage:
    """An AIMessage that requests tool calls."""
    return AIMessage(content=text, tool_calls=list(calls), usage_metadata=_usage())


def ai_text(text: str) -> AIMessage:
    return AIMessage(content=text, usage_metadata=_usage())


def _usage(inp: int = 100, out: int = 20) -> dict[str, int]:
    return {"input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}


class _AnyObject:
    """Stands in for a dict schema: the reply is passed on as it is, and validated by the caller."""

    @staticmethod
    def model_validate(payload: Any) -> Any:
        if not isinstance(payload, dict):
            raise ValueError("structured output is not a JSON object")
        return payload


@dataclass
class ScriptedLLM:
    """A chat model double that plays back a script.

    Each step is consumed by the next call, whatever kind it is: an ``AIMessage`` (for tool-agent
    calls), a dict or Pydantic object (the payload of a structured-output call), an exception to raise,
    or a callable that receives the messages and returns one of those.
    """

    script: list[Step] = field(default_factory=list)
    calls: list[list[BaseMessage]] = field(default_factory=list)
    bound_tools: list[list[str]] = field(default_factory=list)
    schemas: list[str] = field(default_factory=list)

    def _next(self, messages: list[BaseMessage]) -> Any:
        self.calls.append(list(messages))
        if not self.script:
            raise AssertionError(f"ScriptedLLM ran out of steps after {len(self.calls) - 1} calls")
        step = self.script.pop(0)
        if callable(step) and not isinstance(step, (BaseModel, AIMessage)):
            step = step(messages)
        if isinstance(step, Exception):
            raise step
        return step

    # Plain and tool-calling use ------------------------------------------------------------------
    def invoke(self, messages: list[BaseMessage], config: Any = None, **kwargs: Any) -> AIMessage:
        step = self._next(messages)
        if not isinstance(step, AIMessage):
            raise AssertionError(f"expected an AIMessage step, got {type(step).__name__}")
        return step

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> ScriptedLLM:
        self.bound_tools.append([getattr(t, "name", str(t)) for t in tools])
        return self

    # Structured output ---------------------------------------------------------------------------
    def with_structured_output(self, schema: type[BaseModel] | dict[str, Any], include_raw: bool = False,
                               **kwargs: Any):
        """Like LangChain: a model class parses into the model, a JSON-schema dict into a plain dict."""
        if isinstance(schema, dict):
            self.schemas.append(schema["title"])
            schema = _AnyObject
        else:
            self.schemas.append(schema.__name__)

        def run(messages: list[BaseMessage]) -> Any:
            step = self._next(messages)
            payload = step.model_dump() if isinstance(step, BaseModel) else step
            raw = AIMessage(content=json.dumps(payload, ensure_ascii=False, default=str), usage_metadata=_usage(300, 150))
            try:
                parsed, error = schema.model_validate(payload), None
            except Exception as exc:  # noqa: BLE001 - mirrors LangChain's include_raw contract
                parsed, error = None, exc
            if include_raw:
                return {"raw": raw, "parsed": parsed, "parsing_error": error}
            if error:
                raise error
            return parsed

        return RunnableLambda(run)

    @property
    def remaining(self) -> int:
        return len(self.script)
