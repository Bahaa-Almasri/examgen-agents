"""Runs generations: background threads for the API, in-process runs for the CLI (plan §6.3, §13).

``GenerationRunner`` owns the compiled graph and its in-memory checkpointer. A generation is one thread
(``thread_id = generationId``); a feedback turn continues the same thread. The runner keeps a record per
generation (status, progress, usage, the per-agent message trace) and turns it into contract responses.

Safety: at most ``MAX_CONCURRENT_GENERATIONS`` turns run at once (more raise ``GenerationBusy``, which the
API answers with 429 + Retry-After); a turn that runs past the timeout stops at the next step; any error
ends the turn as ``Failed`` with a message that is safe to show, and the details go to the server log.
A Failed turn can be resumed (``resume``): the graph continues from the thread's last checkpoint, so only
the step that failed and the ones after it run again.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, RemoveMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from examgen.config import Settings
from examgen.contract import (
    AgentName,
    AgentTrace,
    Clarification,
    ExamDraft,
    Generation,
    GenerationRequest,
    GenerationStatus,
    MessageTrace,
    Progress,
    QualityReport,
    Rejection,
    TracedMessage,
    TracedToolCall,
    Usage,
    new_generation_id,
    utc_now,
)
from examgen.graph import routers as r
from examgen.graph.agents import AgentOutputError, message_text
from examgen.graph.build import build_graph, make_checkpointer, run_config
from examgen.graph.nodes import GraphDeps, GraphInputError
from examgen.graph.state import ExamGenState
from examgen.llm import LLMConfigError, LLMUnavailableError
from examgen.ports import CourseNotFound, KnowledgeBase
from examgen.tools import build_tools

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 600
RETRY_AFTER_SECONDS = 30
MAX_RECORDS = 200
MAX_TRACE_MESSAGES = 400
MAX_TRACE_CHARS = 4000

#: Which agent's history each channel is.
CHANNEL_AGENTS: dict[str, AgentName] = {
    "intake_messages": AgentName.RequestAnalyst,
    "planner_messages": AgentName.ExamPlanner,
    "author_messages": AgentName.QuestionAuthor,
    "reviewer_messages": AgentName.QualityReviewer,
}


class GenerationNotFound(KeyError):
    """Unknown generationId (or one forgotten after a restart)."""


class GenerationConflict(RuntimeError):
    """The generation is not in a state that allows this action (API 409)."""


class GenerationBusy(RuntimeError):
    """Too many generations are running (API 429 with Retry-After)."""

    def __init__(self, retry_after: int = RETRY_AFTER_SECONDS) -> None:
        super().__init__("Too many generations are running. Try again shortly.")
        self.retry_after = retry_after


class GenerationTimeout(RuntimeError):
    pass


@dataclass
class StepEvent:
    """One finished graph step, for the CLI printer."""

    generation_id: str
    turn: int
    node: str
    update: dict[str, Any]                 # the node's partial update, as returned
    state: ExamGenState                    # the state after the step
    checkpoint_id: str | None
    step: int | None
    next: tuple[str, ...]


StepCallback = Callable[[StepEvent], None]


@dataclass
class _Record:
    generation_id: str
    course_id: str
    request: GenerationRequest
    created_at: datetime
    status: GenerationStatus = GenerationStatus.Running
    turn: int = 1
    draft_version: int = 0
    progress: Progress = field(default_factory=Progress)
    clarification: list[str] | None = None
    rejection: str | None = None
    error: str | None = None
    draft: ExamDraft | None = None
    report: QualityReport | None = None
    usage: Usage = field(default_factory=Usage)
    updated_at: datetime = field(default_factory=utc_now)
    trace: dict[AgentName, list[TracedMessage]] = field(default_factory=dict)
    trace_turn: int = 1


def safe_error(exc: BaseException) -> str:
    """A message about ``exc`` that is safe to return to callers (no internals)."""
    if isinstance(exc, (LLMConfigError, LLMUnavailableError)):
        return str(exc)
    if isinstance(exc, GenerationTimeout):
        return f"The generation took longer than {TIMEOUT_SECONDS // 60} minutes and was stopped."
    if isinstance(exc, AgentOutputError):
        return f"An agent kept returning invalid output ({exc.schema}). Try again or simplify the request."
    if isinstance(exc, CourseNotFound):
        return "The course no longer exists."
    if isinstance(exc, GraphRecursionError):
        return "The generation did not finish within its step limit."
    return "Internal error while generating the exam."


def trace_message(message: BaseMessage, node: str) -> TracedMessage | None:
    kind = type(message).__name__
    if kind not in ("SystemMessage", "HumanMessage", "AIMessage", "ToolMessage"):
        return None
    content = message_text(message)
    if len(content) > MAX_TRACE_CHARS:
        content = content[: MAX_TRACE_CHARS - 1] + "…"
    calls = [TracedToolCall(id=str(c.get("id") or ""), name=c["name"], args=dict(c.get("args") or {}))
             for c in (message.tool_calls if isinstance(message, AIMessage) else [])]
    return TracedMessage(type=kind, node=node, content=content, tool_calls=calls,
                         tool_call_id=message.tool_call_id if isinstance(message, ToolMessage) else None,
                         name=getattr(message, "name", None) if isinstance(message, ToolMessage) else None,
                         status=message.status if isinstance(message, ToolMessage) else None)


class GenerationRunner:
    def __init__(self, settings: Settings, kb: KnowledgeBase, *, llm_factory: Callable | None = None,
                 tool_factory: Callable = build_tools, timeout_seconds: float = TIMEOUT_SECONDS,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self.settings = settings
        self.kb = kb
        self.timeout_seconds = timeout_seconds
        self.clock = clock
        self.checkpointer = make_checkpointer()
        self.graph = build_graph(GraphDeps(settings=settings, kb=kb, llm_factory=llm_factory,
                                           tool_factory=tool_factory, sleep=sleep), self.checkpointer)
        self._slots = threading.BoundedSemaphore(settings.max_concurrent_generations)
        self._executor = ThreadPoolExecutor(max_workers=settings.max_concurrent_generations,
                                            thread_name_prefix="generation")
        self._records: OrderedDict[str, _Record] = OrderedDict()
        self._lock = threading.RLock()

    # ----------------------------------------------------------------------------------------------
    # public API
    # ----------------------------------------------------------------------------------------------

    def start(self, request: GenerationRequest, on_step: StepCallback | None = None) -> Generation:
        """Start a generation in the background. Raises CourseNotFound or GenerationBusy.

        ``on_step`` (optional) sees every graph step, on the generation's worker thread.
        """
        record = self._new_record(request)
        self._acquire()
        payload = {"generation_id": record.generation_id, "course_id": request.course_id, "request": request}
        self._submit(record, payload, on_step)
        return self.get(record.generation_id)

    def feedback(self, generation_id: str, message: str, on_step: StepCallback | None = None) -> Generation:
        """Continue a Completed or NeedsClarification generation in the background."""
        record = self._begin_feedback(generation_id, acquire=True)
        self._submit(record, {"pending_feedback": message}, on_step)
        return self.get(generation_id)

    def resume(self, generation_id: str, on_step: StepCallback | None = None) -> Generation:
        """Continue a Failed turn from its last checkpoint, in the background.

        A checkpoint is saved after every finished step, so only the step that failed and the ones after it
        run again; the plan and the drafts already written are kept. Raises GenerationConflict when the
        generation is not Failed or has no step left to run.
        """
        record = self._begin_resume(generation_id)
        self._submit(record, None, on_step, resume=True)
        return self.get(generation_id)

    def pending_steps(self, generation_id: str) -> tuple[str, ...]:
        """The steps the thread's last checkpoint would run next (empty once a turn has ended)."""
        self._record(generation_id)
        return tuple(self.graph.get_state(run_config(generation_id)).next)

    def run_sync(self, request: GenerationRequest, on_step: StepCallback | None = None) -> Generation:
        """Run a whole generation in this thread (CLI). ``on_step`` sees every graph step."""
        record = self._new_record(request)
        payload = {"generation_id": record.generation_id, "course_id": request.course_id, "request": request}
        self._execute(record, payload, on_step)
        return self.get(record.generation_id)

    def feedback_sync(self, generation_id: str, message: str, on_step: StepCallback | None = None) -> Generation:
        record = self._begin_feedback(generation_id, acquire=False)
        self._execute(record, {"pending_feedback": message}, on_step)
        return self.get(generation_id)

    def get(self, generation_id: str) -> Generation:
        with self._lock:
            return self._snapshot(self._record(generation_id))

    def messages(self, generation_id: str) -> MessageTrace:
        with self._lock:
            record = self._record(generation_id)
            agents = [AgentTrace(agent=agent, messages=list(record.trace.get(agent, [])))
                      for agent in CHANNEL_AGENTS.values()]
            return MessageTrace(generation_id=generation_id, turn=record.trace_turn, agents=agents)

    def state(self, generation_id: str) -> ExamGenState:
        """The checkpointed graph state (CLI ``:state``)."""
        self._record(generation_id)
        return ExamGenState.from_values(self.graph.get_state(run_config(generation_id)).values)

    def history(self, generation_id: str) -> list[Any]:
        """Checkpoint history, newest first (CLI ``:history``)."""
        self._record(generation_id)
        return list(self.graph.get_state_history(run_config(generation_id)))

    def running_count(self) -> int:
        with self._lock:
            return sum(1 for r_ in self._records.values() if r_.status == GenerationStatus.Running)

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=True)

    # ----------------------------------------------------------------------------------------------
    # records
    # ----------------------------------------------------------------------------------------------

    def _record(self, generation_id: str) -> _Record:
        record = self._records.get(generation_id)
        if record is None:
            raise GenerationNotFound(generation_id)
        return record

    def _new_record(self, request: GenerationRequest) -> _Record:
        if self.kb.get_course(request.course_id) is None:
            raise CourseNotFound(request.course_id)
        record = _Record(generation_id=new_generation_id(), course_id=request.course_id, request=request,
                         created_at=utc_now())
        with self._lock:
            self._records[record.generation_id] = record
            self._evict()
        return record

    def _evict(self) -> None:
        while len(self._records) > MAX_RECORDS:
            victim = next((gid for gid, rec in self._records.items() if rec.status != GenerationStatus.Running), None)
            if victim is None:
                return
            del self._records[victim]
            self.checkpointer.delete_thread(victim)

    def _begin_feedback(self, generation_id: str, *, acquire: bool) -> _Record:
        with self._lock:
            record = self._record(generation_id)
            if record.status not in (GenerationStatus.Completed, GenerationStatus.NeedsClarification):
                raise GenerationConflict(
                    f"Feedback is allowed only when the generation is Completed or NeedsClarification "
                    f"(it is {record.status.value}).")
            if acquire:
                self._acquire()
            record.status = GenerationStatus.Running
            record.turn += 1
            record.clarification = record.rejection = record.error = None
            record.progress = Progress(revision_round=0)
            record.updated_at = utc_now()
            return record

    def _begin_resume(self, generation_id: str) -> _Record:
        with self._lock:
            record = self._record(generation_id)
            if record.status != GenerationStatus.Failed:
                raise GenerationConflict(
                    f"Only a Failed generation can be resumed (it is {record.status.value}).")
            pending = self.pending_steps(generation_id)
            if not pending:
                raise GenerationConflict("The failed turn has no step left to run.")
            self._acquire()
            record.status = GenerationStatus.Running
            record.error = None
            record.progress.current_step = pending[0]
            record.updated_at = utc_now()
            return record

    def _acquire(self) -> None:
        if not self._slots.acquire(blocking=False):
            raise GenerationBusy()

    def _submit(self, record: _Record, payload: dict[str, Any] | None, on_step: StepCallback | None = None,
                *, resume: bool = False) -> None:
        def job() -> None:
            try:
                self._execute(record, payload, on_step, resume=resume)
            finally:
                self._slots.release()

        try:
            self._executor.submit(job)
        except RuntimeError:                       # executor shut down
            self._slots.release()
            self._fail(record, RuntimeError("runner is shut down"))

    # ----------------------------------------------------------------------------------------------
    # execution
    # ----------------------------------------------------------------------------------------------

    def _execute(self, record: _Record, payload: dict[str, Any] | None, on_step: StepCallback | None, *,
                 resume: bool = False) -> None:
        """Run one turn. ``payload`` None with ``resume`` continues the thread from its last checkpoint."""
        gid = record.generation_id
        config = run_config(gid, record.request, self.settings.max_revision_rounds)
        started = self.clock()
        deadline = started + self.timeout_seconds
        if not resume:
            with self._lock:
                record.trace = {}
                record.trace_turn = record.turn
        try:
            # durability="sync": each step's checkpoint is saved before the next step starts, so the state
            # read after an update (progress, the printer's checkpoint line) is the state after that step
            for chunk in self.graph.stream(payload, config, stream_mode="updates", durability="sync"):
                for node, update in chunk.items():
                    self._after_step(record, node, update or {}, config, on_step)
                if self.clock() > deadline:
                    raise GenerationTimeout()
            final = ExamGenState.from_values(self.graph.get_state(config).values)
            self._finish(record, final, self.clock() - started)
        except Exception as exc:  # noqa: BLE001 - every failure becomes a Failed generation
            log.error("generation %s failed: %s", gid, type(exc).__name__, exc_info=True)
            self._fail(record, exc, self.clock() - started)

    def _after_step(self, record: _Record, node: str, update: dict[str, Any], config: dict[str, Any],
                    on_step: StepCallback | None) -> None:
        snapshot = self.graph.get_state(config)
        state = ExamGenState.from_values(snapshot.values)
        with self._lock:
            for channel, agent in CHANNEL_AGENTS.items():
                added = [m for m in update.get(channel, []) or [] if not isinstance(m, RemoveMessage)]
                traced = [t for t in (trace_message(m, node) for m in added) if t is not None]
                if traced:
                    kept = record.trace.setdefault(agent, [])
                    kept.extend(traced)
                    del kept[:-MAX_TRACE_MESSAGES]
            steps = record.progress.completed_steps
            if node not in steps:
                steps.append(node)
            total = len(state.plan.problems) if state.plan else 0
            done = sum(1 for k in (state.plan.keys() if state.plan else []) if k in state.problem_drafts)
            record.progress = Progress(current_step=snapshot.next[0] if snapshot.next else None,
                                       completed_steps=steps, revision_round=state.revision_round,
                                       problems_done=done, problems_total=total)
            record.usage = self._usage(state, record.usage.elapsed_seconds)
            record.updated_at = utc_now()
        if on_step is not None:
            configurable = (snapshot.config or {}).get("configurable", {})
            on_step(StepEvent(generation_id=record.generation_id, turn=state.turn, node=node, update=update,
                              state=state, checkpoint_id=configurable.get("checkpoint_id"),
                              step=(snapshot.metadata or {}).get("step"), next=tuple(snapshot.next)))

    @staticmethod
    def _usage(state: ExamGenState, elapsed: float) -> Usage:
        u = state.usage
        return Usage(llm_calls=u.llm_calls, tool_calls=u.tool_calls, input_tokens=u.input_tokens,
                     output_tokens=u.output_tokens, elapsed_seconds=round(max(0.0, elapsed), 1))

    def _finish(self, record: _Record, state: ExamGenState, seconds: float) -> None:
        with self._lock:
            elapsed = record.usage.elapsed_seconds + seconds
            record.usage = self._usage(state, elapsed)
            record.turn = state.turn
            record.progress.current_step = None
            status = GenerationStatus(state.status)
            if status == GenerationStatus.Running:          # the graph ended without a terminal node
                status, state.error = GenerationStatus.Failed, "The generation ended unexpectedly."
            record.status = status
            record.clarification = state.clarification if status == GenerationStatus.NeedsClarification else None
            record.rejection = state.rejection_reason if status == GenerationStatus.Rejected else None
            record.error = state.error if status == GenerationStatus.Failed else None
            if status == GenerationStatus.Completed:
                record.draft, record.report, record.draft_version = state.draft, state.report, state.draft_version
            record.updated_at = utc_now()

    def _fail(self, record: _Record, exc: BaseException, seconds: float = 0.0) -> None:
        with self._lock:
            record.status = GenerationStatus.Failed
            record.error = safe_error(exc)
            record.progress.current_step = None
            record.usage = record.usage.model_copy(
                update={"elapsed_seconds": round(record.usage.elapsed_seconds + max(0.0, seconds), 1)})
            record.updated_at = utc_now()

    # ----------------------------------------------------------------------------------------------
    # responses
    # ----------------------------------------------------------------------------------------------

    @staticmethod
    def _snapshot(record: _Record) -> Generation:
        status = record.status
        show_draft = record.draft is not None and status in (GenerationStatus.Completed, GenerationStatus.Running)
        return Generation(
            generation_id=record.generation_id, course_id=record.course_id, status=status, turn=record.turn,
            draft_version=record.draft_version, progress=record.progress.model_copy(deep=True),
            clarification=Clarification(questions=record.clarification)
            if status == GenerationStatus.NeedsClarification else None,
            rejection=Rejection(reason=record.rejection or "The request is out of scope.")
            if status == GenerationStatus.Rejected else None,
            error=(record.error or "The generation failed.")[:2000] if status == GenerationStatus.Failed else None,
            draft=record.draft if show_draft else None, report=record.report if show_draft else None,
            usage=record.usage.model_copy(), created_at=record.created_at, updated_at=record.updated_at)


def node_agent(node: str) -> AgentName | None:
    """The agent a node belongs to (the printer's header)."""
    return {r.INTAKE: AgentName.RequestAnalyst, r.INTERPRET_FEEDBACK: AgentName.RequestAnalyst,
            r.PLANNER: AgentName.ExamPlanner, r.PLANNER_TOOLS: AgentName.ExamPlanner,
            r.PLAN_FINALIZE: AgentName.ExamPlanner, r.PLANNER_PREPARE: AgentName.ExamPlanner,
            r.AUTHOR_PREPARE: AgentName.QuestionAuthor, r.AUTHOR: AgentName.QuestionAuthor,
            r.AUTHOR_TOOLS: AgentName.QuestionAuthor, r.AUTHOR_FINALIZE: AgentName.QuestionAuthor,
            r.REVIEWER_PREPARE: AgentName.QualityReviewer, r.REVIEWER: AgentName.QualityReviewer,
            r.REVIEWER_TOOLS: AgentName.QualityReviewer, r.REVIEW_FINALIZE: AgentName.QualityReviewer}.get(node)


__all__ = ["GenerationRunner", "GenerationBusy", "GenerationConflict", "GenerationNotFound", "GenerationTimeout",
           "GraphInputError", "StepEvent", "safe_error", "node_agent", "trace_message"]
