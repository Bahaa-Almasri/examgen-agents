"""The production knowledge base: registry (JSON files) plus Chroma index, behind ``ports.KnowledgeBase``.

Status: interface only. To be implemented by the knowledge & retrieval workstream, using
``ingest/loaders.py`` (pdf, docx, pptx, md, txt), chunking, the Chroma index and a registry.
``tests/fakes.py`` has an in-memory implementation of the same protocol.

What the implementation must do (plan section 7):

- Registry: ``DATA_DIR/registry/{courseId}.json`` holds the course profile and the document and question-set
  summaries. Writes are atomic (temp file + replace) and guarded by a lock. The questions themselves (for
  ``get_questions`` and ``list_questions``) may live there too, or in the Chroma metadata. A new
  ``ChromaKnowledgeBase`` on the same ``DATA_DIR`` sees everything an earlier one wrote.
- Chroma: persisted under ``DATA_DIR/chroma``, cosine space, two collections, ``lectures`` and ``questions``.
  Ids are namespaced by course (``"{courseId}:{chunkId}"``), and every query filters on ``course_id``.
  Each collection's metadata records ``llm.embeddings_id(settings)``; when it differs from the current
  settings, ``index_status`` is ModelMismatch and searches raise ``KnowledgeBaseError`` (re-index advice).
- Documents: ``loaders.load_document`` gives pages or slides; split each one with
  ``RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)`` so locations stay exact. Chunk ids
  are ``f"{documentId}#{index:04d}"``. Re-adding an externalId replaces its chunks. No text at all: 0 chunks
  and the warning ``"No extractable text (scanned?)"``.
- Questions: one vector per question, embedding ``ports.source_question_text(question)``. Store the text
  as received. Template placeholders (``[[name:value]]``): validation already marks such a question
  ``hasFigures`` (search and reuse leave it out, and it counts in ``figureQuestionCount``); report
  ``contract.draft_rule_warnings`` in ``QuestionSetSummary.warnings``.
- Deleting a course removes its registry file and every vector it owns, and nothing of other courses.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from examgen.config import Settings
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
)
from examgen.ports import ChunkMatch, QuestionMatch, StoredQuestion

if TYPE_CHECKING:
    from langchain_core.embeddings import Embeddings

_TODO = "the knowledge base is not implemented yet (knowledge & retrieval workstream)"


class ChromaKnowledgeBase:
    """Registry under ``settings.registry_dir`` and Chroma under ``settings.chroma_dir``.

    ``embeddings`` is the embedding model to use; tests pass a small deterministic one. When it is None the
    configured model (``llm.make_embeddings(settings)``) is created on first use, so constructing a knowledge
    base never downloads a model.
    """

    def __init__(self, settings: Settings, *, embeddings: Embeddings | None = None) -> None:
        self.settings = settings
        self._embeddings = embeddings

    # --- courses ---------------------------------------------------------------------------------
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

    # --- lecture documents -----------------------------------------------------------------------
    def add_document(self, course_id: str, form: DocumentUploadForm, filename: str, data: bytes) -> Document:
        raise NotImplementedError(_TODO)

    def list_documents(self, course_id: str) -> list[Document]:
        raise NotImplementedError(_TODO)

    def delete_document(self, course_id: str, external_id: str) -> bool:
        raise NotImplementedError(_TODO)

    # --- question sets ---------------------------------------------------------------------------
    def put_question_set(self, course_id: str, set_id: str, body: QuestionSetUpsertRequest) -> QuestionSetSummary:
        raise NotImplementedError(_TODO)

    def list_question_sets(self, course_id: str) -> list[QuestionSetSummary]:
        raise NotImplementedError(_TODO)

    def delete_question_set(self, course_id: str, set_id: str) -> bool:
        raise NotImplementedError(_TODO)

    def get_questions(self, course_id: str, question_ids: list[str]) -> dict[str, StoredQuestion]:
        raise NotImplementedError(_TODO)

    def list_questions(self, course_id: str) -> list[StoredQuestion]:
        raise NotImplementedError(_TODO)

    # --- search ----------------------------------------------------------------------------------
    def search_chunks(self, course_id: str, query: str, *, k: int = 4, unit: str | None = None,
                      document_ids: Sequence[str] | None = None) -> list[ChunkMatch]:
        raise NotImplementedError(_TODO)

    def search_questions(self, course_id: str, query: str, *, k: int = 5,
                         kinds: Sequence[QuestionSetKind] | None = None, set_ids: Sequence[str] | None = None,
                         unit: str | None = None, question_type: QuestionType | None = None,
                         difficulty: Difficulty | None = None) -> list[QuestionMatch]:
        raise NotImplementedError(_TODO)

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        raise NotImplementedError(_TODO)
