"""The interface between the agent system / HTTP API and the course knowledge base.

The knowledge base owns ingestion (file loaders, chunking, the Chroma index) and the course registry. The
HTTP API and the graph depend only on the ``KnowledgeBase`` protocol below, so either side can be built
and tested on its own. The production implementation lives in ``examgen/ingest/service.py``.

Every method takes ``course_id`` first and must never return data from another course.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from examgen.contract import (
    Course,
    CourseSummary,
    CourseUpsertRequest,
    Document,
    DocumentUploadForm,
    IndexStatus,
    QuestionSetKind,
    QuestionSetSummary,
    QuestionSetUpsertRequest,
    SetQuestion,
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
