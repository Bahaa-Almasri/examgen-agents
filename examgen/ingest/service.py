"""Persist course metadata in JSON and course vectors in Chroma."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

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
    SetQuestion,
    draft_rule_warnings,
    is_valid_external_id,
    utc_now,
)
from examgen.ingest.loaders import load_document
from examgen.ports import (
    ChunkMatch,
    CourseNotFound,
    IngestError,
    KnowledgeBaseError,
    QuestionMatch,
    StoredQuestion,
    source_question_text,
)

if TYPE_CHECKING:
    from langchain_core.embeddings import Embeddings

def _similarity(distance: float) -> float:
    return max(0.0, min(1.0, 1.0 - float(distance)))


def _query_row(result: dict, key: str):
    values = result.get(key)
    return values[0] if values is not None and len(values) else []


class ChromaKnowledgeBase:
    """Registry under ``settings.registry_dir`` and Chroma under ``settings.chroma_dir``.

    ``embeddings`` is the embedding model to use; tests pass a small deterministic one. When it is None the
    configured model (``llm.make_embeddings(settings)``) is created on first use, so constructing a knowledge
    base never downloads a model.
    """

    def __init__(self, settings: Settings, *, embeddings: Embeddings | None = None) -> None:
        self.settings = settings
        self._embeddings = embeddings
        self._client_instance = None
        self._lecture_collection = None
        self._question_collection = None
        self._registry_lock = self._lock

    _lock = threading.RLock()

    # --- courses ---------------------------------------------------------------------------------
    def get_course(self, course_id: str) -> Course | None:
        record = self._read_record(course_id)
        return Course.model_validate(record["course"]) if record else None

    def upsert_course(self, course_id: str, body: CourseUpsertRequest) -> Course:
        now = utc_now()
        with self._registry_lock:
            record = self._read_record(course_id) or {"documents": {}, "question_sets": {}}
            previous = Course.model_validate(record["course"]) if record.get("course") else None
            course = Course(course_id=course_id, created_at=previous.created_at if previous else now,
                            updated_at=now, **body.model_dump(by_alias=False))
            record["course"] = course.model_dump(mode="json")
            self._write_record(course_id, record)
        return course

    def delete_course(self, course_id: str) -> bool:
        with self._registry_lock:
            path = self._record_path(course_id)
            if not path.is_file():
                return False
            for collection in self._existing_collections():
                try:
                    collection.delete(where={"course_id": course_id})
                except Exception as exc:
                    raise KnowledgeBaseError("Could not remove the course index.") from exc
            path.unlink()
            return True

    def course_summary(self, course_id: str) -> CourseSummary | None:
        record = self._read_record(course_id)
        if record is None:
            return None
        course = Course.model_validate(record["course"])
        docs = [Document.model_validate(item) for item in record.get("documents", {}).values()]
        sets = [QuestionSetSummary.model_validate(item["summary"])
                for item in record.get("question_sets", {}).values()]
        return CourseSummary(
            **course.model_dump(by_alias=False),
            document_count=len(docs), lecture_chunk_count=sum(doc.chunk_count for doc in docs),
            question_set_count=len(sets),
            bank_question_count=sum(item.question_count for item in sets if item.kind == QuestionSetKind.Bank),
            past_exam_question_count=sum(item.question_count for item in sets
                                         if item.kind == QuestionSetKind.PastExam),
        )

    def course_count(self) -> int:
        return sum(1 for path in self.settings.registry_dir.glob("*.json") if path.is_file()) \
            if self.settings.registry_dir.exists() else 0

    def index_status(self) -> IndexStatus:
        current_id = self._embedding_id()
        for collection in self._existing_collections():
            if (collection.metadata or {}).get("embeddings_id") != current_id:
                return IndexStatus.ModelMismatch
        return IndexStatus.Ready if self.course_count() else IndexStatus.Empty

    # --- lecture documents -----------------------------------------------------------------------
    def add_document(self, course_id: str, form: DocumentUploadForm, filename: str, data: bytes) -> Document:
        self._require_course(course_id)
        loaded = load_document(filename, data)
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)
        chunk_rows: list[tuple[str, str | None]] = []
        for record in loaded.records:
            for text in splitter.split_text(record.text):
                chunk_rows.append((text, record.location))

        collection = self._collections()[0]
        try:
            texts = [row[0] for row in chunk_rows]
            vectors = self._embedding().embed_documents(texts) if texts else []
            collection.delete(where=self._where(course_id, document_id=form.external_id))
            if chunk_rows:
                ids = [f"{course_id}:{form.external_id}#{index:04d}" for index in range(len(chunk_rows))]
                metadatas = []
                for index, (_, location) in enumerate(chunk_rows):
                    metadata = {"course_id": course_id, "document_id": form.external_id,
                                "chunk_id": f"{form.external_id}#{index:04d}", "title": form.title,
                                "index": index}
                    if form.unit is not None:
                        metadata["unit"] = form.unit
                    if location is not None:
                        metadata["location"] = location
                    metadatas.append(metadata)
                collection.add(ids=ids, documents=texts, embeddings=vectors, metadatas=metadatas)
        except KnowledgeBaseError:
            raise
        except Exception as exc:
            raise IngestError("Could not index the document.") from exc

        doc = Document(external_id=form.external_id, kind=form.kind, title=form.title, unit=form.unit,
                       page_count=loaded.page_count, chunk_count=len(chunk_rows),
                       warnings=[] if chunk_rows else ["No extractable text (scanned?)"], indexed_at=utc_now())
        with self._registry_lock:
            record = self._read_record(course_id)
            record.setdefault("documents", {})[form.external_id] = doc.model_dump(mode="json")
            self._write_record(course_id, record)
        return doc

    def list_documents(self, course_id: str) -> list[Document]:
        record = self._read_record(course_id)
        if record is None:
            raise CourseNotFound(course_id)
        return [Document.model_validate(record["documents"][key])
                for key in sorted(record.get("documents", {}))]

    def document_chunks(self, course_id: str, external_id: str) -> list[dict[str, Any]]:
        """The indexed chunks of one document, in order (read-only; used by the demo console)."""
        if self.get_course(course_id) is None:
            return []
        try:
            found = self._collections()[0].get(where=self._where(course_id, document_id=external_id),
                                               include=["documents", "metadatas"])
        except Exception as exc:
            raise KnowledgeBaseError("Could not read the lecture index.") from exc
        rows = [{"chunkId": (meta or {}).get("chunk_id", ""), "index": (meta or {}).get("index", 0),
                 "location": (meta or {}).get("location"), "text": text or ""}
                for text, meta in zip(found.get("documents") or [], found.get("metadatas") or [])]
        return sorted(rows, key=lambda row: row["index"])

    def delete_document(self, course_id: str, external_id: str) -> bool:
        with self._registry_lock:
            record = self._read_record(course_id)
            if record is None or external_id not in record.get("documents", {}):
                return False
            try:
                self._collections()[0].delete(where=self._where(course_id, document_id=external_id))
            except Exception as exc:
                raise KnowledgeBaseError("Could not remove the document index.") from exc
            del record["documents"][external_id]
            self._write_record(course_id, record)
            return True

    # --- question sets ---------------------------------------------------------------------------
    def put_question_set(self, course_id: str, set_id: str, body: QuestionSetUpsertRequest) -> QuestionSetSummary:
        self._require_course(course_id)
        warnings = [f"{question.external_id}: {warning}" for question in body.questions
                    for warning in draft_rule_warnings(question)]
        summary = QuestionSetSummary(
            external_id=set_id, kind=body.kind, title=body.title,
            exam_type=body.exam_type, held_on=body.held_on,
            question_count=len(body.questions),
            figure_question_count=sum(question.has_figures for question in body.questions),
            units=sorted({question.unit for question in body.questions if question.unit}),
            warnings=warnings, indexed_at=utc_now(),
        )
        collection = self._collections()[1]
        try:
            texts = [source_question_text(question) for question in body.questions]
            vectors = self._embedding().embed_documents(texts) if texts else []
            collection.delete(where=self._where(course_id, set_id=set_id))
            if body.questions:
                ids, metadatas = [], []
                for question in body.questions:
                    ids.append(f"{course_id}:{set_id}#{question.external_id}")
                    metadata = {
                        "course_id": course_id, "set_id": set_id,
                        "set_kind": body.kind.value, "set_title": body.title,
                        "question_id": question.external_id,
                        "question_json": question.model_dump_json(),
                        "has_figures": question.has_figures,
                    }
                    if question.unit is not None:
                        metadata["unit"] = question.unit
                    metadata["question_type"] = question.question_type.value
                    if question.difficulty is not None:
                        metadata["difficulty"] = question.difficulty.value
                    metadatas.append(metadata)
                collection.add(ids=ids, documents=texts, embeddings=vectors, metadatas=metadatas)
        except Exception as exc:
            raise KnowledgeBaseError("Could not index the question set.") from exc

        with self._registry_lock:
            record = self._read_record(course_id)
            record.setdefault("question_sets", {})[set_id] = {
                "body": body.model_dump(mode="json"), "summary": summary.model_dump(mode="json")}
            self._write_record(course_id, record)
        return summary

    def list_question_sets(self, course_id: str) -> list[QuestionSetSummary]:
        record = self._read_record(course_id)
        if record is None:
            raise CourseNotFound(course_id)
        return [QuestionSetSummary.model_validate(record["question_sets"][key]["summary"])
                for key in sorted(record.get("question_sets", {}))]

    def delete_question_set(self, course_id: str, set_id: str) -> bool:
        with self._registry_lock:
            record = self._read_record(course_id)
            if record is None or set_id not in record.get("question_sets", {}):
                return False
            try:
                self._collections()[1].delete(where=self._where(course_id, set_id=set_id))
            except Exception as exc:
                raise KnowledgeBaseError("Could not remove the question-set index.") from exc
            del record["question_sets"][set_id]
            self._write_record(course_id, record)
            return True

    def get_questions(self, course_id: str, question_ids: list[str]) -> dict[str, StoredQuestion]:
        wanted = set(question_ids)
        return {item.question.external_id: item for item in self.list_questions(course_id)
                if item.question.external_id in wanted}

    def list_questions(self, course_id: str) -> list[StoredQuestion]:
        record = self._read_record(course_id)
        if record is None:
            return []
        result = []
        for set_id in sorted(record.get("question_sets", {})):
            item = record["question_sets"][set_id]
            body = QuestionSetUpsertRequest.model_validate(item["body"])
            for question in body.questions:
                result.append(StoredQuestion(set_id, body.kind, body.title, question))
        return result

    # --- search ----------------------------------------------------------------------------------
    def search_chunks(self, course_id: str, query: str, *, k: int = 4, unit: str | None = None,
                      document_ids: Sequence[str] | None = None) -> list[ChunkMatch]:
        if k <= 0 or (document_ids is not None and len(document_ids) == 0) or self.get_course(course_id) is None:
            return []
        collection = self._checked_collection(0)
        count = collection.count()
        if not count:
            return []
        where = self._where(course_id, unit=unit, document_ids=document_ids)
        try:
            query_vector = self._embedding().embed_query(query)
            found = collection.query(
                query_embeddings=[query_vector],
                n_results=min(20, count), where=where,
                include=["documents", "metadatas", "distances", "embeddings"],
            )
        except Exception as exc:
            raise KnowledgeBaseError("Could not search the lecture index.") from exc
        ids = _query_row(found, "ids")
        if not ids:
            return []
        documents = _query_row(found, "documents")
        metadatas = _query_row(found, "metadatas")
        distances = _query_row(found, "distances")
        vectors = _query_row(found, "embeddings")
        import numpy as np
        from langchain_core.vectorstores.utils import maximal_marginal_relevance

        chosen = maximal_marginal_relevance(np.asarray(query_vector), vectors, k=min(k, len(ids)), lambda_mult=0.5)
        matches = []
        for index in chosen:
            metadata = metadatas[index]
            matches.append(ChunkMatch(
                chunk_id=metadata["chunk_id"], document_id=metadata["document_id"],
                title=metadata["title"], location=metadata.get("location"), unit=metadata.get("unit"),
                text=documents[index], similarity=_similarity(distances[index]),
            ))
        return matches

    def search_questions(self, course_id: str, query: str, *, k: int = 5,
                         kinds: Sequence[QuestionSetKind] | None = None, set_ids: Sequence[str] | None = None,
                         unit: str | None = None, question_type: QuestionType | None = None,
                         difficulty: Difficulty | None = None) -> list[QuestionMatch]:
        if (k <= 0 or (kinds is not None and len(kinds) == 0) or
                (set_ids is not None and len(set_ids) == 0) or self.get_course(course_id) is None):
            return []
        collection = self._checked_collection(1)
        count = collection.count()
        if not count:
            return []
        where = self._where(course_id, kinds=[str(kind) for kind in kinds] if kinds is not None else None,
                            set_ids=set_ids, unit=unit,
                            question_type=str(question_type) if question_type is not None else None,
                            difficulty=str(difficulty) if difficulty is not None else None,
                            has_figures=False)
        try:
            found = collection.query(
                query_embeddings=[self._embedding().embed_query(query)],
                n_results=min(count, k), where=where,
                include=["metadatas", "distances"],
            )
        except Exception as exc:
            raise KnowledgeBaseError("Could not search the question index.") from exc
        metadatas = _query_row(found, "metadatas")
        distances = _query_row(found, "distances")
        results = []
        for metadata, distance in zip(metadatas, distances):
            question = SetQuestion.model_validate_json(metadata["question_json"])
            stored = StoredQuestion(metadata["set_id"], QuestionSetKind(metadata["set_kind"]),
                                    metadata["set_title"], question)
            results.append(QuestionMatch(stored=stored, similarity=_similarity(distance)))
        results.sort(key=lambda match: (-match.similarity, match.stored.set_id,
                                        match.stored.question.external_id or ""))
        return results[:k]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        self._checked_collection(0)
        return self._embedding().embed_documents(list(texts))

    # --- storage and Chroma helpers -----------------------------------------------------------------

    def _embedding_id(self) -> str:
        from examgen.llm import embeddings_id

        return embeddings_id(self.settings)

    def _embedding(self) -> Embeddings:
        if self._embeddings is None:
            from examgen.llm import make_embeddings

            self._embeddings = make_embeddings(self.settings)
        return self._embeddings

    def _client(self):
        if self._client_instance is None:
            try:
                import chromadb

                self.settings.chroma_dir.mkdir(parents=True, exist_ok=True)
                self._client_instance = chromadb.PersistentClient(path=str(self.settings.chroma_dir))
            except Exception as exc:
                raise KnowledgeBaseError("Could not open the vector index.") from exc
        return self._client_instance

    def _existing_collections(self):
        try:
            names = {getattr(item, "name", item) for item in self._client().list_collections()}
            return [self._client().get_collection(name) for name in ("lectures", "questions") if name in names]
        except KnowledgeBaseError:
            raise
        except Exception as exc:
            raise KnowledgeBaseError("Could not inspect the vector index.") from exc

    def _collections(self):
        if self._lecture_collection is not None and self._question_collection is not None:
            self._check_metadata([self._lecture_collection, self._question_collection])
            return self._lecture_collection, self._question_collection
        metadata = {"hnsw:space": "cosine", "embeddings_id": self._embedding_id()}
        try:
            client = self._client()
            self._lecture_collection = client.get_or_create_collection("lectures", metadata=metadata)
            self._question_collection = client.get_or_create_collection("questions", metadata=metadata)
            self._check_metadata([self._lecture_collection, self._question_collection])
            return self._lecture_collection, self._question_collection
        except KnowledgeBaseError:
            raise
        except Exception as exc:
            raise KnowledgeBaseError("Could not open the vector collections.") from exc

    def _check_metadata(self, collections) -> None:
        expected = self._embedding_id()
        if any((item.metadata or {}).get("embeddings_id") != expected for item in collections):
            raise KnowledgeBaseError("The index uses a different embedding model; re-index the course.")

    def _checked_collection(self, index: int):
        collections = self._collections()
        return collections[index]

    def _record_path(self, course_id: str) -> Path:
        if not is_valid_external_id(course_id):
            raise CourseNotFound("Invalid course ID.")
        return self.settings.registry_dir / f"{course_id}.json"

    def _read_record(self, course_id: str) -> dict | None:
        path = self._record_path(course_id)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise KnowledgeBaseError("The course registry entry could not be read.") from exc

    def _write_record(self, course_id: str, record: dict) -> None:
        directory = self.settings.registry_dir
        directory.mkdir(parents=True, exist_ok=True)
        path = self._record_path(course_id)
        temp = path.with_suffix(".json.tmp")
        data = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        try:
            temp.write_text(data, encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(temp, path)
                    return
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        except Exception as exc:
            raise KnowledgeBaseError("Could not save the course registry.") from exc

    def _require_course(self, course_id: str) -> Course:
        course = self.get_course(course_id)
        if course is None:
            raise CourseNotFound(course_id)
        return course

    @staticmethod
    def _where(course_id: str, *, document_id: str | None = None, document_ids: Sequence[str] | None = None,
               unit: str | None = None, set_id: str | None = None, set_ids: Sequence[str] | None = None,
               kinds: Sequence[str] | None = None, question_type: str | None = None,
               difficulty: str | None = None, has_figures: bool | None = None) -> dict:
        clauses: list[dict] = [{"course_id": course_id}]
        if document_id is not None:
            clauses.append({"document_id": document_id})
        if document_ids is not None:
            if len(document_ids) == 0:
                return {"$and": [{"course_id": course_id}, {"document_id": ""}]}
            clauses.append({"document_id": {"$in": list(document_ids)}})
        if unit is not None:
            clauses.append({"unit": unit})
        if set_id is not None:
            clauses.append({"set_id": set_id})
        if set_ids is not None:
            clauses.append({"set_id": {"$in": list(set_ids)}})
        if kinds is not None:
            clauses.append({"set_kind": {"$in": list(kinds)}})
        if question_type is not None:
            clauses.append({"question_type": question_type})
        if difficulty is not None:
            clauses.append({"difficulty": difficulty})
        if has_figures is not None:
            clauses.append({"has_figures": has_figures})
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}
