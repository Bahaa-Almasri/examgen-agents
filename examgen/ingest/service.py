"""The production knowledge base: registry (JSON files) plus Chroma index, behind ``ports.KnowledgeBase``.

Status: interface only. To be implemented by the knowledge & retrieval workstream, using
``ingest/loaders.py`` (pdf, docx, pptx, md, txt), ``ingest/chunking.py``, ``ingest/index.py`` and
``registry.py``. ``tests/fakes.py`` has an in-memory implementation of the same protocol.

Template placeholders (``[[name:value]]``, see ``contract.find_placeholders``): validation already marks a
question that contains one as ``hasFigures`` (so search and reuse leave it out, and it counts in
``figureQuestionCount``). Store the text as received, but embed ``contract.strip_placeholders(text)``, and
report ``draft_rule_warnings`` (which names the placeholders) in ``QuestionSetSummary.warnings``.
"""

from __future__ import annotations

from examgen.config import Settings
from examgen.contract import (
    Course,
    CourseSummary,
    CourseUpsertRequest,
    Document,
    DocumentUploadForm,
    IndexStatus,
    QuestionSetSummary,
    QuestionSetUpsertRequest,
)
from examgen.ports import StoredQuestion

_TODO = "the knowledge base is not implemented yet (knowledge & retrieval workstream)"


class ChromaKnowledgeBase:
    """Registry under ``settings.registry_dir`` and Chroma under ``settings.chroma_dir``."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def get_course(self, course_id: str) -> Course | None:
        raise NotImplementedError(_TODO)

    def upsert_course(self, course_id: str, body: CourseUpsertRequest) -> Course:
        raise NotImplementedError(_TODO)

    def delete_course(self, course_id: str) -> bool:
        raise NotImplementedError(_TODO)

    def course_summary(self, course_id: str) -> CourseSummary | None:
        raise NotImplementedError(_TODO)

    def course_count(self) -> int:
        raise NotImplementedError(_TODO)

    def index_status(self) -> IndexStatus:
        raise NotImplementedError(_TODO)

    def add_document(self, course_id: str, form: DocumentUploadForm, filename: str, data: bytes) -> Document:
        raise NotImplementedError(_TODO)

    def list_documents(self, course_id: str) -> list[Document]:
        raise NotImplementedError(_TODO)

    def delete_document(self, course_id: str, external_id: str) -> bool:
        raise NotImplementedError(_TODO)

    def put_question_set(self, course_id: str, set_id: str, body: QuestionSetUpsertRequest) -> QuestionSetSummary:
        raise NotImplementedError(_TODO)

    def list_question_sets(self, course_id: str) -> list[QuestionSetSummary]:
        raise NotImplementedError(_TODO)

    def delete_question_set(self, course_id: str, set_id: str) -> bool:
        raise NotImplementedError(_TODO)

    def get_questions(self, course_id: str, question_ids: list[str]) -> dict[str, StoredQuestion]:
        raise NotImplementedError(_TODO)
