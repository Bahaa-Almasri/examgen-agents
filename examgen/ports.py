"""The interface between the agent system / HTTP API and the course knowledge base.

The knowledge base owns ingestion (file loaders, chunking, the Chroma index) and the course registry. The
HTTP API and the graph depend only on the ``KnowledgeBase`` protocol below, so either side can be built
and tested on its own. The production implementation lives in ``examgen/ingest/service.py``.

Every method that takes ``course_id`` must never return data from another course.

Questions are embedded as ``question_embedding_text``: the question and its options, without the problem
intro or the answer. The index and the novelty check use the same text, so their similarities agree.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from examgen.contract import (
    Course,
    CourseSummary,
    CourseUpsertRequest,
    Difficulty,
    Document,
    DocumentUploadForm,
    IndexStatus,
    QuestionSetKind,
    QuestionSetSummary,
    QuestionSetUpsertRequest,
    QuestionType,
    SetQuestion,
    SourceQuestion,
    strip_placeholders,
)


class KnowledgeBaseError(Exception):
    """Base class for knowledge-base errors the API turns into HTTP errors."""


class CourseNotFound(KnowledgeBaseError):
    """The course id is not registered (HTTP 404)."""


class IngestError(KnowledgeBaseError):
    """A file or question set could not be ingested, e.g. a corrupt PDF (HTTP 422).

    The message is shown to the caller, so it must not contain file contents or server paths.
    """


@dataclass(frozen=True)
class StoredQuestion:
    """A question from an indexed question set, with the set it belongs to."""

    set_id: str
    set_kind: QuestionSetKind
    set_title: str
    question: SetQuestion


@dataclass(frozen=True)
class ChunkMatch:
    """A lecture chunk found by ``search_chunks``."""

    chunk_id: str              # "{documentId}#{index:04d}", e.g. "lec-05#0012"
    document_id: str
    title: str                 # the document's title
    location: str | None       # "p. 6" (PDF page), "slide 7" (PPTX), a DOCX heading, or None (MD/TXT)
    unit: str | None           # the document's unit
    text: str                  # the whole chunk
    similarity: float          # cosine similarity to the query, 0..1


@dataclass(frozen=True)
class QuestionMatch:
    """A question found by ``search_questions``."""

    stored: StoredQuestion
    similarity: float          # cosine similarity to the query, 0..1


def question_embedding_text(question_text: str, option_texts: Sequence[str] = ()) -> str:
    """The text embedded for one question, in the index and in novelty checks alike.

    The question, a newline, then its options joined with ``" | "``; without the problem intro or the answer:
    what a student reads for this question alone. Questions that share an intro are therefore not
    near-duplicates of each other. Template placeholders are removed (``contract.strip_placeholders``).
    """
    options = " | ".join(t.strip() for t in option_texts if t and t.strip())
    text = f"{question_text.strip()}\n{options}" if options else question_text.strip()
    return strip_placeholders(text)


def source_question_text(question: SourceQuestion) -> str:
    """``question_embedding_text`` of an ingested or ``alreadyOnExam`` question (its intro if it has no text)."""
    return question_embedding_text(question.question_text or question.problem_intro or "",
                                   [o.option_text for o in question.options])


@runtime_checkable
class KnowledgeBase(Protocol):
    """Course registry plus vector index, scoped by course."""

    # --- courses ---------------------------------------------------------------------------------
    def get_course(self, course_id: str) -> Course | None:
        """The course profile, or None when the course is unknown."""

    def upsert_course(self, course_id: str, body: CourseUpsertRequest) -> Course:
        """Create or update a course profile. Keeps createdAt on update."""

    def delete_course(self, course_id: str) -> bool:
        """Remove the course, its registry entry and every vector indexed for it. False if unknown."""

    def course_summary(self, course_id: str) -> CourseSummary | None:
        """Profile plus material counts, or None when the course is unknown."""

    def course_count(self) -> int:
        """Number of registered courses."""

    def index_status(self) -> IndexStatus:
        """Ready, Empty, or ModelMismatch (index built with another embedding model)."""

    # --- lecture documents -----------------------------------------------------------------------
    def add_document(self, course_id: str, form: DocumentUploadForm, filename: str, data: bytes) -> Document:
        """Index an uploaded file, replacing any earlier document with the same externalId.

        The API has already checked the course exists, the file suffix, the size and the PDF magic bytes.
        Raises CourseNotFound or IngestError. A file without extractable text is indexed with 0 chunks
        and the warning "No extractable text (scanned?)"; that is not an error.
        """

    def list_documents(self, course_id: str) -> list[Document]:
        """Documents of the course, ordered by externalId."""

    def delete_document(self, course_id: str, external_id: str) -> bool:
        """Remove a document and its chunks. False if unknown."""

    # --- question sets ---------------------------------------------------------------------------
    def put_question_set(self, course_id: str, set_id: str, body: QuestionSetUpsertRequest) -> QuestionSetSummary:
        """Create or replace a bank or past exam: one vector per question. Raises CourseNotFound."""

    def list_question_sets(self, course_id: str) -> list[QuestionSetSummary]:
        """Question sets of the course, ordered by externalId."""

    def delete_question_set(self, course_id: str, set_id: str) -> bool:
        """Remove a question set and its vectors. False if unknown."""

    def get_questions(self, course_id: str, question_ids: list[str]) -> dict[str, StoredQuestion]:
        """Look up questions by externalId across all sets of the course (unknown ids are left out)."""

    def list_questions(self, course_id: str) -> list[StoredQuestion]:
        """Every question of the course, figure questions included: sets by externalId, questions in set order.

        Unknown course: an empty list.
        """

    # --- search ----------------------------------------------------------------------------------
    def search_chunks(self, course_id: str, query: str, *, k: int = 4, unit: str | None = None,
                      document_ids: Sequence[str] | None = None) -> list[ChunkMatch]:
        """Up to ``k`` lecture chunks of the course for ``query``, best first.

        Diverse results: max marginal relevance over the 20 nearest chunks. ``unit`` keeps chunks of
        documents with that unit. ``document_ids`` (when not None) keeps only those documents; an empty list
        returns nothing. Unknown course: an empty list. Raises KnowledgeBaseError when the index was built
        with another embedding model (``index_status`` is ModelMismatch).
        """

    def search_questions(self, course_id: str, query: str, *, k: int = 5,
                         kinds: Sequence[QuestionSetKind] | None = None, set_ids: Sequence[str] | None = None,
                         unit: str | None = None, question_type: QuestionType | None = None,
                         difficulty: Difficulty | None = None) -> list[QuestionMatch]:
        """Up to ``k`` bank and past-exam questions of the course for ``query``, most similar first.

        Never returns questions with ``hasFigures``. Each filter, when not None, keeps only matching
        questions (empty ``kinds`` or ``set_ids`` return nothing). Unknown course: an empty list. Raises
        KnowledgeBaseError on an embedding-model mismatch, like ``search_chunks``.
        """

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts as documents with the index's embedding model, for comparing texts with each other.

        The ``search_*`` methods embed their query as a search query, which is not symmetric. Novelty checks
        compare question with question, so they embed both sides here.
        """
