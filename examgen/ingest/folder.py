"""Ingest a whole course folder (``python -m examgen ingest`` and ``ingest-sample``).

The folder layout and the manifest format are described in ``sample_data/README.md``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from examgen.config import PROJECT_ROOT
from examgen.contract import (
    ALLOWED_DOCUMENT_SUFFIXES,
    Course,
    CourseUpsertRequest,
    Document,
    DocumentUploadForm,
    ExternalId,
    QuestionSetSummary,
    QuestionSetUpsertRequest,
)
from examgen.ingest.loaders import load_document
from examgen.ports import IngestError, KnowledgeBase

SAMPLE_DATA_DIR = PROJECT_ROOT / "sample_data"
_EXTERNAL_ID = TypeAdapter(ExternalId)


@dataclass
class FolderIngestReport:
    """What ``ingest_course_folder`` indexed, in manifest order."""

    course: Course
    documents: list[Document] = field(default_factory=list)
    question_sets: list[QuestionSetSummary] = field(default_factory=list)


def sample_course_dir(course_id: str = "db101") -> Path:
    """The folder of a sample course shipped in ``sample_data/``."""
    return SAMPLE_DATA_DIR / course_id


def ingest_course_folder(kb: KnowledgeBase, course_id: str, folder: Path) -> FolderIngestReport:
    """Validate course files before indexing them in manifest order."""
    folder = Path(folder)
    try:
        _EXTERNAL_ID.validate_python(course_id)
        course_body = CourseUpsertRequest.model_validate(_read_json(folder / "course.json"))
        manifest = _read_json(folder / "manifest.json")
        document_entries = manifest["documents"]
        set_entries = manifest["questionSets"]
        if not isinstance(document_entries, list) or not isinstance(set_entries, list):
            raise ValueError("invalid manifest")

        prepared_documents: list[tuple[DocumentUploadForm, str, bytes]] = []
        for entry in document_entries:
            if not isinstance(entry, dict):
                raise ValueError("invalid document entry")
            form = DocumentUploadForm.model_validate({key: value for key, value in entry.items() if key != "file"})
            path = _safe_child(folder, entry["file"])
            if path.suffix.lower() not in ALLOWED_DOCUMENT_SUFFIXES:
                raise ValueError("unsupported document type")
            if form.unit is not None and form.unit not in course_body.units:
                raise ValueError("document unit is not in the course")
            data = path.read_bytes()
            # Parse during preflight so a corrupt later file cannot leave earlier items indexed.
            load_document(path.name, data)
            prepared_documents.append((form, path.name, data))

        prepared_sets: list[tuple[str, QuestionSetUpsertRequest]] = []
        for entry in set_entries:
            if not isinstance(entry, dict):
                raise ValueError("invalid question-set entry")
            set_id = _EXTERNAL_ID.validate_python(entry["externalId"])
            path = _safe_child(folder, entry["file"])
            body = QuestionSetUpsertRequest.model_validate(_read_json(path))
            prepared_sets.append((set_id, body))
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError("The course folder is missing or contains invalid files.") from exc

    course = kb.upsert_course(course_id, course_body)
    documents = [kb.add_document(course_id, form, filename, data)
                 for form, filename, data in prepared_documents]
    question_sets = [kb.put_question_set(course_id, set_id, body) for set_id, body in prepared_sets]
    return FolderIngestReport(course=course, documents=documents, question_sets=question_sets)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _safe_child(folder: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).anchor:
        raise ValueError("invalid relative path")
    base = folder.resolve()
    path = (base / relative).resolve()
    if path == base or base not in path.parents:
        raise ValueError("path escapes course folder")
    if not path.is_file():
        raise FileNotFoundError
    return path
