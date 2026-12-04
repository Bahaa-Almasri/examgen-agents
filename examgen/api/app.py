"""The HTTP service (plan §6.3): FastAPI app factory, auth, input checks and the endpoints.

Responses are the contract models serialized with ``to_json_dict()``; errors are problem+json. Every
endpoint except ``GET /health`` requires ``X-Service-Key``. Run one worker: generations live in memory.
"""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import PurePath
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from examgen import __version__
from examgen.api.errors import ApiError, install_error_handlers
from examgen.config import Settings, get_settings
from examgen.contract import (
    ALLOWED_DOCUMENT_SUFFIXES,
    CourseUpsertRequest,
    DocumentUploadForm,
    FeedbackRequest,
    GenerationRequest,
    Health,
    IndexStatus,
    QuestionSetUpsertRequest,
    is_valid_external_id,
    is_valid_generation_id,
)
from examgen.llm import embeddings_model_name
from examgen.ports import CourseNotFound, KnowledgeBase
from examgen.runtime.runner import GenerationRunner

log = logging.getLogger(__name__)

_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"
_MULTIPART_OVERHEAD = 64 * 1024


def ok(model: Any, status: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    if isinstance(model, list):
        return JSONResponse([m.to_json_dict() for m in model], status_code=status, headers=headers)
    return JSONResponse(model.to_json_dict(), status_code=status, headers=headers)


# --------------------------------------------------------------------------------------------------
# Dependencies
# --------------------------------------------------------------------------------------------------


def settings_of(request: Request) -> Settings:
    return request.app.state.settings


def kb_of(request: Request) -> KnowledgeBase:
    return request.app.state.kb


def runner_of(request: Request) -> GenerationRunner:
    return request.app.state.runner


def require_service_key(request: Request,
                        x_service_key: Annotated[str | None, Header(alias="X-Service-Key")] = None) -> None:
    settings = settings_of(request)
    if settings.allow_no_auth:
        return
    expected = settings.agent_service_key.get_secret_value().encode()
    given = (x_service_key or "").encode()
    if not given or not hmac.compare_digest(given, expected):
        raise ApiError(401, "Missing or wrong X-Service-Key.")


def check_id(value: str, name: str) -> str:
    if not is_valid_external_id(value):
        raise ApiError(400, f"{name} must match ^[A-Za-z0-9._-]{{1,64}}$ and not be only dots.")
    return value


def course_id_param(course_id: str) -> str:
    return check_id(course_id, "courseId")


def external_id_param(external_id: str) -> str:
    return check_id(external_id, "externalId")


def generation_id_param(generation_id: str) -> str:
    if not is_valid_generation_id(generation_id):
        raise ApiError(400, "generationId must look like gen_ followed by 32 hex digits.")
    return generation_id


CourseId = Annotated[str, Depends(course_id_param)]
ExternalId = Annotated[str, Depends(external_id_param)]
GenerationId = Annotated[str, Depends(generation_id_param)]
KB = Annotated[KnowledgeBase, Depends(kb_of)]
Runner = Annotated[GenerationRunner, Depends(runner_of)]


def require_course(kb: KnowledgeBase, course_id: str) -> None:
    if kb.get_course(course_id) is None:
        raise CourseNotFound(course_id)


# --------------------------------------------------------------------------------------------------
# Uploads
# --------------------------------------------------------------------------------------------------


def check_upload(filename: str, data: bytes) -> None:
    """Type checks for an uploaded document (415 on mismatch). Nothing uploaded is ever executed."""
    suffix = PurePath(filename).suffix.lower()
    if suffix not in ALLOWED_DOCUMENT_SUFFIXES:
        raise ApiError(415, f"Unsupported file type {suffix or '(none)'}; use one of "
                            f"{', '.join(ALLOWED_DOCUMENT_SUFFIXES)}.")
    if suffix == ".pdf" and not data.startswith(_PDF_MAGIC):
        raise ApiError(415, "The file is not a PDF.")
    if suffix in (".docx", ".pptx") and not data.startswith(_ZIP_MAGIC):
        raise ApiError(415, f"The file is not a {suffix[1:].upper()} document.")
    if suffix in (".md", ".txt"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ApiError(415, "Text files must be UTF-8.") from None
        if "\x00" in text:
            raise ApiError(415, "The file is not a text file.")


async def read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks, size = [], 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise ApiError(413, f"The file is larger than {limit // (1024 * 1024)} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


# --------------------------------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------------------------------

public = APIRouter()
v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_service_key)])


@public.get("/health", tags=["health"])
def health(request: Request) -> JSONResponse:
    settings, kb = settings_of(request), kb_of(request)
    try:
        index_status, courses = kb.index_status(), kb.course_count()
    except Exception:  # noqa: BLE001 - health must answer even when the index is broken
        log.warning("health: knowledge base unavailable", exc_info=True)
        index_status, courses = IndexStatus.Empty, 0
    return ok(Health(version=__version__, llm_provider=settings.llm_provider, llm_model=settings.llm_model or "",
                     embeddings_provider=settings.embeddings_provider,
                     embeddings_model=embeddings_model_name(settings), index_status=index_status,
                     course_count=courses))


# courses -----------------------------------------------------------------------------------------


@v1.put("/courses/{course_id}", tags=["courses"])
def put_course(course_id: CourseId, body: CourseUpsertRequest, kb: KB) -> JSONResponse:
    return ok(kb.upsert_course(course_id, body))


@v1.get("/courses/{course_id}", tags=["courses"])
def get_course(course_id: CourseId, kb: KB) -> JSONResponse:
    summary = kb.course_summary(course_id)
    if summary is None:
        raise CourseNotFound(course_id)
    return ok(summary)


@v1.delete("/courses/{course_id}", status_code=204, tags=["courses"])
def delete_course(course_id: CourseId, kb: KB) -> Response:
    if not kb.delete_course(course_id):
        raise CourseNotFound(course_id)
    return Response(status_code=204)


# documents ---------------------------------------------------------------------------------------


@v1.post("/courses/{course_id}/documents", status_code=201, tags=["documents"])
async def upload_document(request: Request, course_id: CourseId, kb: KB,
                          file: Annotated[UploadFile, File(description="PDF, DOCX, PPTX, MD or TXT")],
                          external_id: Annotated[str, Form(alias="externalId")],
                          kind: Annotated[str, Form()], title: Annotated[str, Form()],
                          unit: Annotated[str | None, Form()] = None) -> JSONResponse:
    form = DocumentUploadForm.model_validate({"externalId": external_id, "kind": kind, "title": title, "unit": unit})
    require_course(kb, course_id)
    filename = PurePath(file.filename or "").name
    data = await read_limited(file, settings_of(request).max_upload_bytes)
    check_upload(filename, data)
    document = kb.add_document(course_id, form, filename, data)
    return ok(document, 201)


@v1.get("/courses/{course_id}/documents", tags=["documents"])
def list_documents(course_id: CourseId, kb: KB) -> JSONResponse:
    require_course(kb, course_id)
    return ok(kb.list_documents(course_id))


@v1.delete("/courses/{course_id}/documents/{external_id}", status_code=204, tags=["documents"])
def delete_document(course_id: CourseId, external_id: ExternalId, kb: KB) -> Response:
    require_course(kb, course_id)
    if not kb.delete_document(course_id, external_id):
        raise ApiError(404, "Unknown document.")
    return Response(status_code=204)


# question sets -----------------------------------------------------------------------------------


@v1.put("/courses/{course_id}/question-sets/{external_id}", tags=["question sets"])
def put_question_set(course_id: CourseId, external_id: ExternalId, body: QuestionSetUpsertRequest,
                     kb: KB) -> JSONResponse:
    require_course(kb, course_id)
    return ok(kb.put_question_set(course_id, external_id, body))


@v1.get("/courses/{course_id}/question-sets", tags=["question sets"])
def list_question_sets(course_id: CourseId, kb: KB) -> JSONResponse:
    require_course(kb, course_id)
    return ok(kb.list_question_sets(course_id))


@v1.delete("/courses/{course_id}/question-sets/{external_id}", status_code=204, tags=["question sets"])
def delete_question_set(course_id: CourseId, external_id: ExternalId, kb: KB) -> Response:
    require_course(kb, course_id)
    if not kb.delete_question_set(course_id, external_id):
        raise ApiError(404, "Unknown question set.")
    return Response(status_code=204)


# generations -------------------------------------------------------------------------------------


@v1.post("/generations", status_code=202, tags=["generations"])
def start_generation(body: GenerationRequest, runner: Runner) -> JSONResponse:
    generation = runner.start(body)
    return ok(generation, 202, headers={"Location": f"/v1/generations/{generation.generation_id}"})


@v1.get("/generations/{generation_id}", tags=["generations"])
def get_generation(generation_id: GenerationId, runner: Runner) -> JSONResponse:
    return ok(runner.get(generation_id))


@v1.post("/generations/{generation_id}/feedback", status_code=202, tags=["generations"])
def post_feedback(generation_id: GenerationId, body: FeedbackRequest, runner: Runner) -> JSONResponse:
    generation = runner.feedback(generation_id, body.message)
    return ok(generation, 202, headers={"Location": f"/v1/generations/{generation_id}"})


@v1.get("/generations/{generation_id}/messages", tags=["generations"])
def get_messages(generation_id: GenerationId, runner: Runner) -> JSONResponse:
    return ok(runner.messages(generation_id))


# --------------------------------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------------------------------


def create_app(settings: Settings | None = None, *, kb: KnowledgeBase | None = None,
               runner: GenerationRunner | None = None) -> FastAPI:
    settings = settings or get_settings()
    if kb is None:
        from examgen.ingest.service import ChromaKnowledgeBase

        kb = ChromaKnowledgeBase(settings)
    runner = runner or GenerationRunner(settings, kb)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.allow_no_auth:
            log.warning("ALLOW_NO_AUTH=true: the API accepts requests without X-Service-Key. Local demos only.")
        elif settings.agent_service_key.get_secret_value() == "change-me":
            log.warning("AGENT_SERVICE_KEY still has its example value; set a secret value in .env.")
        yield
        runner.shutdown(wait=False)

    app = FastAPI(title="Exam generator agents", version=__version__, lifespan=lifespan,
                  description="Drafts exams with a multi-agent LangGraph pipeline. Every result is a draft that "
                              "an instructor must review; this service never publishes anything.")
    app.state.settings, app.state.kb, app.state.runner = settings, kb, runner

    @app.middleware("http")
    async def limit_body_size(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > settings.max_upload_bytes + _MULTIPART_OVERHEAD:
            from examgen.api.errors import problem

            return problem(413, f"The request body is larger than {settings.max_upload_mb} MB.")
        return await call_next(request)

    install_error_handlers(app)
    app.include_router(public)
    app.include_router(v1)
    return app
