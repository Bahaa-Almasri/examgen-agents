"""HTTP server of the demo console (``python -m examgen ui``).

Serves the React app from ``ui/dist`` and a JSON API under ``/ui-api``. Generations started here report every
graph step, and the page polls for new steps. Finished turns are also saved to ``out/ui-runs/`` so a run can
be opened again later. Local demos only: there is no authentication, so keep it on 127.0.0.1.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from examgen.config import PROJECT_ROOT, Settings, get_settings
from examgen.contract import (
    ALLOWED_DOCUMENT_SUFFIXES,
    DocumentKind,
    DocumentUploadForm,
    FeedbackRequest,
    Generation,
    GenerationRequest,
    GenerationStatus,
    QuestionSetUpsertRequest,
    is_valid_generation_id,
    utc_now,
)
from examgen.graph import routers as r
from examgen.graph.schemas import ExamPlan, FeedbackPlan, IntakeResult, ProblemDraft, ReviewReport
from examgen.graph.state import ExamGenState
from examgen.llm import embeddings_id, structured_schema
from examgen.ports import CourseNotFound, KnowledgeBase, KnowledgeBaseError, source_question_text
from examgen.runtime.runner import GenerationBusy, GenerationConflict, GenerationNotFound, GenerationRunner, StepEvent
from examgen.ui.scenarios import find_scenario, scenarios_json
from examgen.ui.trace import graph_json, path_tags, route_options, state_summary, step_event

log = logging.getLogger(__name__)

COURSE_ID = "db101"
UI_DIST = PROJECT_ROOT / "ui" / "dist"
RUNS_DIR = PROJECT_ROOT / "out" / "ui-runs"
STRUCTURED_MODELS = (IntakeResult, FeedbackPlan, ExamPlan, ProblemDraft, ReviewReport)
FEEDBACK_STATUSES = (GenerationStatus.Completed, GenerationStatus.NeedsClarification)


class RunLog:
    """The events of one generation: appended on its worker thread, read by the page."""

    def __init__(self, title: str, scenario_id: str | None, options: dict[str, list[str]]) -> None:
        self.generation_id = ""
        self.title = title
        self.scenario_id = scenario_id
        self.created_at = utc_now().isoformat()
        self.saved: tuple[int, str] | None = None
        self._events: list[dict[str, Any]] = []
        self._options = options
        self._previous = state_summary(ExamGenState())
        self._turn_started = time.monotonic()
        self._lock = threading.Lock()

    def add(self, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if event.get("kind") == "turn":
                self._turn_started = time.monotonic()
            event["seq"] = len(self._events) + 1
            event["at"] = round(time.monotonic() - self._turn_started, 1)
            self._events.append(event)
        return event

    def discard(self, event: dict[str, Any]) -> None:
        with self._lock:
            if self._events and self._events[-1] is event:
                self._events.pop()

    def on_step(self, step: StepEvent) -> None:
        try:
            event = step_event(step, self._previous, self._options)
        except Exception:  # noqa: BLE001 - recording must never break a generation
            log.warning("could not record step %s", step.node, exc_info=True)
            return
        self._previous = event["state"]
        self.add(event)

    def since(self, after: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            return self._events[max(0, after):]


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
CHUNK_SIZE, CHUNK_OVERLAP = 1000, 150          # as in the knowledge base's text splitter


class DocumentBody(BaseModel):
    external_id: str = Field(alias="externalId", max_length=100)
    title: str = Field(max_length=200)
    unit: str | None = Field(default=None, max_length=100)
    filename: str = Field(max_length=200)
    data_base64: str = Field(alias="dataBase64")


class QuestionSetBody(BaseModel):
    external_id: str = Field(alias="externalId", max_length=100)
    body: dict[str, Any]


class StartBody(BaseModel):
    scenario_id: str | None = Field(default=None, alias="scenarioId")
    request: dict[str, Any] | None = None
    title: str | None = Field(default=None, max_length=200)


class FeedbackBody(BaseModel):
    message: str


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _validation_message(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])


def _load_recorded(generation_id: str) -> dict[str, Any] | None:
    path = RUNS_DIR / f"{generation_id}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def create_ui_app(settings: Settings | None = None, *, kb: KnowledgeBase | None = None,
                  runner: GenerationRunner | None = None, course_id: str = COURSE_ID) -> FastAPI:
    settings = settings or get_settings()
    if kb is None:
        from examgen.ingest.service import ChromaKnowledgeBase

        kb = ChromaKnowledgeBase(settings)
    runner = runner or GenerationRunner(settings, kb)
    graph = graph_json(runner.graph)
    options = route_options(graph)
    runs: dict[str, RunLog] = {}
    runs_lock = threading.Lock()
    api = APIRouter(prefix="/ui-api")

    def live_run(generation_id: str) -> RunLog | None:
        with runs_lock:
            return runs.get(generation_id)

    def checkpoint_list(generation_id: str, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id = {e["checkpoint"]["id"]: e for e in events if e.get("kind") == "step"}
        items = []
        for snapshot in runner.history(generation_id):
            checkpoint_id = (snapshot.config or {}).get("configurable", {}).get("checkpoint_id")
            parent_id = ((snapshot.parent_config or {}).get("configurable") or {}).get("checkpoint_id")
            metadata = snapshot.metadata or {}
            state = ExamGenState.from_values(snapshot.values) if snapshot.values else ExamGenState()
            event = by_id.get(checkpoint_id)
            items.append({
                "id": checkpoint_id, "parentId": parent_id, "step": metadata.get("step"),
                "source": metadata.get("source"), "next": list(snapshot.next), "createdAt": snapshot.created_at,
                "node": event["node"] if event else None, "seq": event["seq"] if event else None,
                "turn": state.turn, "state": state_summary(state),
            })
        return items

    def save(run: RunLog, generation: Generation) -> None:
        key = (generation.turn, generation.status.value)
        if run.saved == key:
            return
        events = run.since()
        try:
            payload = {"generationId": run.generation_id, "title": run.title, "scenarioId": run.scenario_id,
                       "createdAt": run.created_at, "generation": generation.to_json_dict(), "events": events,
                       "paths": path_tags(events), "checkpoints": checkpoint_list(run.generation_id, events)}
            RUNS_DIR.mkdir(parents=True, exist_ok=True)
            (RUNS_DIR / f"{run.generation_id}.json").write_text(json.dumps(payload, ensure_ascii=False),
                                                                encoding="utf-8")
            run.saved = key
        except Exception:  # noqa: BLE001 - saving a copy is best effort
            log.warning("could not save run %s", run.generation_id, exc_info=True)

    # ---- course, graph, scenarios ---------------------------------------------------------------

    @api.get("/info")
    def info() -> dict[str, Any]:
        summary = kb.course_summary(course_id)
        key = settings.google_api_key.get_secret_value() if settings.google_api_key else ""
        return {
            "courseId": course_id,
            "course": summary.to_json_dict() if summary else None,
            "documents": [d.to_json_dict() for d in kb.list_documents(course_id)] if summary else [],
            "questionSets": [s.to_json_dict() for s in kb.list_question_sets(course_id)] if summary else [],
            "indexStatus": kb.index_status().value,
            "llmProvider": settings.llm_provider,
            "llmModel": settings.llm_model or "",
            "llmReady": bool(settings.llm_model) and (settings.llm_provider != "google_genai" or bool(key)),
            "llmMaxRpm": settings.llm_max_rpm,
            "embeddings": embeddings_id(settings),
            "maxRevisionRounds": settings.max_revision_rounds,
            "novelty": {"similar": settings.novelty_similar, "tooSimilar": settings.novelty_too_similar},
            "toolRounds": {"planner": r.PLANNER_TOOL_ROUNDS, "author": r.AUTHOR_TOOL_ROUNDS,
                           "reviewer": r.REVIEWER_TOOL_ROUNDS},
        }

    @api.post("/ingest-sample")
    def ingest_sample() -> Any:
        from examgen.ingest.folder import ingest_course_folder, sample_course_dir

        try:
            report = ingest_course_folder(kb, course_id, sample_course_dir(course_id))
        except (KnowledgeBaseError, OSError) as exc:
            return _error(500, f"Ingestion failed: {exc}")
        return {"documents": len(report.documents), "questionSets": len(report.question_sets)}

    @api.get("/graph")
    def graph_structure() -> dict[str, Any]:
        return graph

    @api.get("/scenarios")
    def scenarios() -> list[dict[str, Any]]:
        return scenarios_json()

    @api.get("/schemas")
    def schemas() -> dict[str, Any]:
        out = {}
        for model in STRUCTURED_MODELS:
            wire = structured_schema(settings, model)
            out[model.__name__] = {"doc": (model.__doc__ or "").strip(), "schema": model.model_json_schema(),
                                   "wire": wire if isinstance(wire, dict) else None}
        return out

    # ---- runs -----------------------------------------------------------------------------------

    @api.post("/runs")
    def start_run(body: StartBody) -> Any:
        scenario = find_scenario(body.scenario_id) if body.scenario_id else None
        if body.scenario_id and scenario is None:
            return _error(404, "Unknown scenario.")
        raw = body.request if body.request is not None else (scenario.to_json()["request"] if scenario else None)
        if raw is None:
            return _error(400, "Choose a scenario or send a request.")
        try:
            request = GenerationRequest.model_validate(raw)
        except ValidationError as exc:
            return _error(400, "The request is not valid: " + _validation_message(exc))
        run = RunLog(body.title or (scenario.title if scenario else "Custom request"),
                     scenario.id if scenario else None, options)
        run.add({"kind": "turn", "turn": 1, "input": {"type": "request", "request": request.to_json_dict()}})
        try:
            generation = runner.start(request, on_step=run.on_step)
        except CourseNotFound:
            return _error(404, f"Course {request.course_id} is not indexed yet. Ingest the sample course first.")
        except GenerationBusy as exc:
            return _error(429, str(exc))
        run.generation_id = generation.generation_id
        with runs_lock:
            runs[generation.generation_id] = run
        return {"generationId": generation.generation_id}

    @api.get("/runs")
    def list_runs() -> list[dict[str, Any]]:
        with runs_lock:
            live = list(runs.values())
        items = []
        for run in reversed(live):
            try:
                generation = runner.get(run.generation_id)
            except GenerationNotFound:
                continue
            items.append({"generationId": run.generation_id, "title": run.title, "scenarioId": run.scenario_id,
                          "createdAt": run.created_at, "status": generation.status.value, "turn": generation.turn,
                          "recorded": False, "paths": path_tags(run.since())})
        seen = {item["generationId"] for item in items}
        files = sorted(RUNS_DIR.glob("gen_*.json"), key=lambda p: p.stat().st_mtime, reverse=True) \
            if RUNS_DIR.is_dir() else []
        for path in files[:40]:
            if path.stem in seen or not is_valid_generation_id(path.stem):
                continue
            data = _load_recorded(path.stem)
            if data is None:
                continue
            items.append({"generationId": path.stem, "title": data.get("title"), "scenarioId": data.get("scenarioId"),
                          "createdAt": data.get("createdAt"), "status": data["generation"]["status"],
                          "turn": data["generation"]["turn"], "recorded": True, "paths": data.get("paths", [])})
        return items

    @api.get("/runs/{generation_id}")
    def get_run(generation_id: str, after: int = 0) -> Any:
        if not is_valid_generation_id(generation_id):
            return _error(400, "Invalid generation id.")
        run = live_run(generation_id)
        if run is None:
            data = _load_recorded(generation_id)
            if data is None:
                return _error(404, "Unknown run.")
            return {**{k: data.get(k) for k in ("generationId", "title", "scenarioId", "createdAt", "generation",
                                                 "paths")},
                    "events": data["events"][max(0, after):], "recorded": True}
        try:
            generation = runner.get(generation_id)
        except GenerationNotFound:
            return _error(404, "The run is no longer in memory.")
        events = run.since(after)
        if generation.status != GenerationStatus.Running:
            save(run, generation)
        resume_from = list(runner.pending_steps(generation_id)) if generation.status == GenerationStatus.Failed else []
        return {"generationId": generation_id, "title": run.title, "scenarioId": run.scenario_id,
                "createdAt": run.created_at, "generation": generation.to_json_dict(), "events": events,
                "paths": path_tags(run.since()), "recorded": False, "resumeFrom": resume_from}

    @api.post("/runs/{generation_id}/resume")
    def resume_run(generation_id: str) -> Any:
        run = live_run(generation_id) if is_valid_generation_id(generation_id) else None
        if run is None:
            return _error(404, "Resuming needs a run from this session (opened recordings are read-only).")
        try:
            current = runner.get(generation_id)
            pending = list(runner.pending_steps(generation_id))
        except GenerationNotFound:
            return _error(404, "The run is no longer in memory.")
        if current.status != GenerationStatus.Failed or not pending:
            return _error(409, "Only a failed run with a step left to run can be resumed.")
        turn = run.add({"kind": "turn", "turn": current.turn,
                        "input": {"type": "resume", "error": current.error, "next": pending}})
        try:
            runner.resume(generation_id, on_step=run.on_step)
        except GenerationConflict as exc:
            run.discard(turn)
            return _error(409, str(exc))
        except GenerationBusy as exc:
            run.discard(turn)
            return _error(429, str(exc))
        return {"generationId": generation_id}

    @api.post("/runs/{generation_id}/feedback")
    def send_feedback(generation_id: str, body: FeedbackBody) -> Any:
        run = live_run(generation_id) if is_valid_generation_id(generation_id) else None
        if run is None:
            return _error(404, "Feedback needs a run from this session (opened recordings are read-only).")
        try:
            FeedbackRequest.model_validate({"message": body.message})
        except ValidationError:
            return _error(400, "Feedback must be 1 to 2000 characters.")
        try:
            current = runner.get(generation_id)
        except GenerationNotFound:
            return _error(404, "The run is no longer in memory.")
        if current.status not in FEEDBACK_STATUSES:
            return _error(409, f"Feedback is possible when the run is Completed or NeedsClarification "
                               f"(it is {current.status.value}).")
        turn = run.add({"kind": "turn", "turn": current.turn + 1,
                        "input": {"type": "feedback", "message": body.message.strip()}})
        try:
            runner.feedback(generation_id, body.message.strip(), on_step=run.on_step)
        except GenerationConflict as exc:
            run.discard(turn)
            return _error(409, str(exc))
        except GenerationBusy as exc:
            run.discard(turn)
            return _error(429, str(exc))
        return {"generationId": generation_id}

    @api.get("/runs/{generation_id}/checkpoints")
    def checkpoints(generation_id: str) -> Any:
        if not is_valid_generation_id(generation_id):
            return _error(400, "Invalid generation id.")
        run = live_run(generation_id)
        if run is None:
            data = _load_recorded(generation_id)
            return data.get("checkpoints", []) if data else _error(404, "Unknown run.")
        try:
            return checkpoint_list(generation_id, run.since())
        except GenerationNotFound:
            return _error(404, "The run is no longer in memory.")
        except RuntimeError:                       # the checkpointer changed while being read
            return _error(503, "The run is writing a checkpoint. Try again.")

    # ---- vector search --------------------------------------------------------------------------

    @api.get("/rag/search")
    def rag_search(q: str, target: Literal["lectures", "questions"] = "lectures", k: int = 5,
                   unit: str | None = None) -> Any:
        query = q.strip()
        if not 1 <= len(query) <= 500:
            return _error(400, "The query must be 1 to 500 characters.")
        k = max(1, min(k, 8))
        started = time.perf_counter()
        try:
            vector = kb.embed_texts([query])[0]
            if target == "lectures":
                hits = [{"id": m.chunk_id, "title": m.title, "source": m.document_id, "location": m.location,
                         "unit": m.unit, "text": m.text, "similarity": round(m.similarity, 4)}
                        for m in kb.search_chunks(course_id, query, k=k, unit=unit or None)]
            else:
                hits = [{"id": f"{m.stored.set_id}#{m.stored.question.external_id}", "title": m.stored.set_title,
                         "source": m.stored.set_id, "location": m.stored.set_kind.value,
                         "unit": m.stored.question.unit, "text": source_question_text(m.stored.question),
                         "similarity": round(m.similarity, 4)}
                        for m in kb.search_questions(course_id, query, k=k, unit=unit or None)]
        except KnowledgeBaseError as exc:
            return _error(409, str(exc))
        return {"query": query, "target": target, "embeddings": embeddings_id(settings), "dimensions": len(vector),
                "vectorPreview": [round(v, 4) for v in vector[:10]],
                "ms": round((time.perf_counter() - started) * 1000), "hits": hits}

    # ---- course material ------------------------------------------------------------------------

    dimensions: list[int] = []

    def embedding_size() -> int | None:
        if not dimensions:
            try:
                dimensions.append(len(kb.embed_texts(["dimension probe"])[0]))
            except Exception:  # noqa: BLE001 - informational only
                return None
        return dimensions[0]

    @api.get("/material")
    def material() -> Any:
        summary = kb.course_summary(course_id)
        if summary is None:
            return {"indexed": False}
        return {
            "indexed": True,
            "course": summary.to_json_dict(),
            "documents": [d.to_json_dict() for d in kb.list_documents(course_id)],
            "questionSets": [q.to_json_dict() for q in kb.list_question_sets(course_id)],
            "store": {"vectorDatabase": "Chroma (persistent, cosine distance)", "collections": ["lectures", "questions"],
                      "embeddings": embeddings_id(settings), "dimensions": embedding_size(),
                      "chunkSize": CHUNK_SIZE, "chunkOverlap": CHUNK_OVERLAP,
                      "fileTypes": list(ALLOWED_DOCUMENT_SUFFIXES)},
        }

    @api.get("/material/documents/{external_id}")
    def document_chunks(external_id: str) -> Any:
        reader = getattr(kb, "document_chunks", None)
        if reader is None:
            return {"externalId": external_id, "chunks": [], "note": "This knowledge base cannot list chunks."}
        try:
            return {"externalId": external_id, "chunks": reader(course_id, external_id)}
        except KnowledgeBaseError as exc:
            return _error(409, str(exc))

    @api.get("/material/question-sets/{external_id}")
    def question_set(external_id: str) -> Any:
        questions = [{"externalId": q.question.external_id, "type": q.question.question_type.value,
                      "unit": q.question.unit, "difficulty": getattr(q.question.difficulty, "value", q.question.difficulty),
                      "text": source_question_text(q.question)}
                     for q in kb.list_questions(course_id) if q.set_id == external_id]
        return {"externalId": external_id, "questions": questions}

    @api.post("/material/documents")
    def upload_document(body: DocumentBody) -> Any:
        if not body.filename.lower().endswith(ALLOWED_DOCUMENT_SUFFIXES):
            return _error(400, f"Upload one of: {', '.join(ALLOWED_DOCUMENT_SUFFIXES)}.")
        try:
            data = base64.b64decode(body.data_base64, validate=True)
        except (binascii.Error, ValueError):
            return _error(400, "The file could not be read.")
        if not data or len(data) > MAX_UPLOAD_BYTES:
            return _error(400, "The file must be between 1 byte and 10 MB.")
        try:
            form = DocumentUploadForm.model_validate({"externalId": body.external_id, "kind": DocumentKind.Lecture,
                                                      "title": body.title, "unit": body.unit})
        except ValidationError as exc:
            return _error(400, "The details are not valid: " + _validation_message(exc))
        started = time.perf_counter()
        try:
            document = kb.add_document(course_id, form, body.filename, data)
        except KnowledgeBaseError as exc:
            return _error(409, str(exc))
        return {"document": document.to_json_dict(), "ms": round((time.perf_counter() - started) * 1000)}

    @api.post("/material/question-sets")
    def import_question_set(body: QuestionSetBody) -> Any:
        try:
            request = QuestionSetUpsertRequest.model_validate(body.body)
        except ValidationError as exc:
            return _error(400, "The question set is not valid: " + _validation_message(exc))
        started = time.perf_counter()
        try:
            summary = kb.put_question_set(course_id, body.external_id, request)
        except (KnowledgeBaseError, ValueError) as exc:
            return _error(409, str(exc))
        return {"questionSet": summary.to_json_dict(), "ms": round((time.perf_counter() - started) * 1000)}

    # ---- app ------------------------------------------------------------------------------------

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        runner.shutdown(wait=False)

    app = FastAPI(title="examgen demo console", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.middleware("http")
    async def json_posts_only(request: Request, call_next):
        # a page on another site can't send a JSON POST here without a CORS preflight, which this server never answers
        if request.method == "POST" and not request.headers.get("content-type", "").startswith("application/json"):
            return _error(415, "Send JSON.")
        return await call_next(request)

    app.include_router(api)
    if (UI_DIST / "index.html").is_file():
        app.mount("/", StaticFiles(directory=UI_DIST, html=True), name="ui")
    else:
        @app.get("/", response_class=HTMLResponse)
        def not_built() -> str:
            return ("<p>The demo console is not built yet. In <code>ui/</code> run <code>npm install</code> and "
                    "<code>npm run build</code>, then restart, or run <code>npm run dev</code>.</p>")
    return app
