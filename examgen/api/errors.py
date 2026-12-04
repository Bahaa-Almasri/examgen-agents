"""problem+json errors (plan §6.1) and the exception handlers that produce them."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from examgen.contract import ProblemDetails
from examgen.ports import CourseNotFound, IngestError, KnowledgeBaseError
from examgen.runtime.runner import GenerationBusy, GenerationConflict, GenerationNotFound

log = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class ApiError(Exception):
    """An error with an HTTP status and a message that is safe to show."""

    def __init__(self, status: int, detail: str | None = None, *, errors: dict[str, list[str]] | None = None,
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(detail or HTTPStatus(status).phrase)
        self.status = status
        self.detail = detail
        self.errors = errors
        self.headers = headers or {}


def problem(status: int, detail: str | None = None, *, errors: dict[str, list[str]] | None = None,
            headers: dict[str, str] | None = None) -> JSONResponse:
    body = ProblemDetails(title=HTTPStatus(status).phrase, status=status, detail=detail, errors=errors)
    return JSONResponse(body.to_json_dict(), status_code=status, media_type=PROBLEM_JSON, headers=headers)


def field_errors(errors: list[dict[str, Any]], *, skip: tuple[str, ...] = ("body",)) -> dict[str, list[str]]:
    """Pydantic errors grouped by field path (camelCase, dotted; ``$`` for the whole object)."""
    grouped: dict[str, list[str]] = {}
    for err in errors:
        loc = [str(part) for part in err.get("loc", ()) if str(part) not in skip]
        message = str(err.get("msg", "invalid")).removeprefix("Value error, ")
        grouped.setdefault(".".join(loc) or "$", []).append(message)
    return grouped


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return problem(exc.status, exc.detail, errors=exc.errors, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(e.get("type") == "json_invalid" for e in errors):
            return problem(400, "The request body is not valid JSON.")
        return problem(422, "The request failed validation.", errors=field_errors(list(errors)))

    @app.exception_handler(ValidationError)
    async def model_validation(_: Request, exc: ValidationError) -> JSONResponse:
        return problem(422, "The request failed validation.", errors=field_errors(exc.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail != HTTPStatus(exc.status_code).phrase else None
        return problem(exc.status_code, detail, headers=getattr(exc, "headers", None))

    @app.exception_handler(CourseNotFound)
    async def course_not_found(_: Request, exc: CourseNotFound) -> JSONResponse:
        return problem(404, "Unknown course.")

    @app.exception_handler(GenerationNotFound)
    async def generation_not_found(_: Request, exc: GenerationNotFound) -> JSONResponse:
        return problem(404, "Unknown generation. Generations are kept in memory and are lost on restart.")

    @app.exception_handler(GenerationConflict)
    async def generation_conflict(_: Request, exc: GenerationConflict) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(GenerationBusy)
    async def generation_busy(_: Request, exc: GenerationBusy) -> JSONResponse:
        return problem(429, str(exc), headers={"Retry-After": str(exc.retry_after)})

    @app.exception_handler(IngestError)
    async def ingest_error(_: Request, exc: IngestError) -> JSONResponse:
        return problem(422, str(exc) or "The content could not be ingested.")

    @app.exception_handler(KnowledgeBaseError)
    async def knowledge_base_error(_: Request, exc: KnowledgeBaseError) -> JSONResponse:
        log.error("knowledge base error: %s", type(exc).__name__, exc_info=exc)
        return problem(500, "The knowledge base failed.")

    @app.exception_handler(NotImplementedError)
    async def not_implemented(_: Request, exc: NotImplementedError) -> JSONResponse:
        return problem(501, "This part of the service is not implemented yet.")

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error: %s", type(exc).__name__, exc_info=exc)
        return problem(500, "Internal server error.")
