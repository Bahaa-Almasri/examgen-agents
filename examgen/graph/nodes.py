"""The graph's nodes (plan §11). Each node reads the state and returns a partial update.

Nodes are bound methods of ``Nodes(deps)``, so they share the dependencies (settings, knowledge base, chat
models, tool factory) without globals, and tests can swap in scripted models and fake tools.

Errors: an exception raised by a node ends the run; the runner turns it into ``Failed`` with a safe
message. Recoverable problems become warnings instead: a tool error is an error ToolMessage the agent can
react to, a problem the author cannot write is left out with a warning, and a failed review is reported
as incomplete.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from pydantic import ValidationError

from examgen.config import Settings
from examgen.contract import NoveltyVerdict, ReuseMode, SourceKind
from examgen.graph import prompts
from examgen.graph.agents import AgentOutputError, agent_step, dangling_tool_calls, describe_error, structured_call
from examgen.graph.assemble import AssembleError, AssembleInputs, assemble_draft, novelty_text
from examgen.graph.schemas import (
    Blueprint,
    ExamPlan,
    FeedbackPlan,
    IntakeResult,
    ProblemDraft,
    ReviewIssue,
    ReviewReport,
    apply_request,
    canonical_unit,
    merge_review,
    normalize_plan,
    normalize_problem,
    normalize_review,
)
from examgen.graph.state import CourseProfile, ExamGenState, Hints, SourceRef, UsageStats
from examgen.llm import ChatModelFactory, Role, structured_output_kwargs, structured_schema
from examgen.ports import CourseNotFound, KnowledgeBase
from examgen.tools import build_tools
from examgen.tools.base import (
    TOOL_CALCULATE,
    TOOL_CHECK_NOVELTY,
    TOOL_COURSE_CATALOG,
    TOOL_SEARCH_LECTURES,
    TOOL_SEARCH_QUESTION_BANK,
    LectureHit,
    NoveltyItem,
    NoveltyMatch,
    QuestionHit,
    ToolContext,
    truncate,
)

log = logging.getLogger(__name__)

#: Which tools each agent may call (plan §8). The Request Analyst has none.
AGENT_TOOLSETS: dict[str, tuple[str, ...]] = {
    "planner": (TOOL_COURSE_CATALOG, TOOL_SEARCH_LECTURES, TOOL_SEARCH_QUESTION_BANK),
    "author": (TOOL_SEARCH_LECTURES, TOOL_SEARCH_QUESTION_BANK, TOOL_CALCULATE),
    "reviewer": (TOOL_SEARCH_LECTURES, TOOL_CHECK_NOVELTY, TOOL_CALCULATE),
}

MAX_SOURCES_IN_PROMPT = 8
MAX_CLARIFYING_QUESTIONS = 10
_ALL_NONE_OF_ABOVE_ASKED = re.compile(r"\b(all|none)\s+of\s+the\s+above\b", re.IGNORECASE)


class GraphInputError(RuntimeError):
    """The first invocation of a thread lacks generation_id, course_id or request."""


@dataclass
class GraphDeps:
    settings: Settings
    kb: KnowledgeBase
    llm_factory: Callable[[Role], BaseChatModel] | None = None
    tool_factory: Callable[[ToolContext], dict[str, BaseTool]] = build_tools
    sleep: Callable[[float], None] = time.sleep

    def __post_init__(self) -> None:
        if self.llm_factory is None:
            self.llm_factory = ChatModelFactory(self.settings)


def _reset(system: str, human: str) -> list:
    """A fresh channel: drop the old history, then the system prompt and the task."""
    return [RemoveMessage(id=REMOVE_ALL_MESSAGES), SystemMessage(system), HumanMessage(human)]


def _add_usage(*parts: UsageStats) -> UsageStats:
    return UsageStats(**{name: sum(getattr(p, name) for p in parts) for name in UsageStats.model_fields})


def _clip_questions(questions: list[str]) -> list[str]:
    cleaned = [truncate(q, 1000) for q in questions if q and q.strip()]
    return list(dict.fromkeys(cleaned))[:MAX_CLARIFYING_QUESTIONS] or ["Could you clarify what the exam should cover?"]


def question_key(problem_key: str, slot_index: int) -> str:
    return f"{problem_key}q{slot_index + 1}"


def parse_sources(tool_name: str, content: str) -> dict[str, SourceRef]:
    """Citable sources in a search tool's JSON result, keyed by citation id."""
    if tool_name not in (TOOL_SEARCH_LECTURES, TOOL_SEARCH_QUESTION_BANK):
        return {}
    try:
        items = json.loads(content)
    except (TypeError, ValueError):
        return {}
    found: dict[str, SourceRef] = {}
    for item in items if isinstance(items, list) else []:
        try:
            if tool_name == TOOL_SEARCH_LECTURES:
                hit = LectureHit.model_validate(item)
                ref = SourceRef(chunk_id=hit.chunk_id, source_kind=SourceKind.Lecture, source_id=hit.document_id,
                                title=hit.title, location=hit.location, unit=hit.unit, text=hit.text)
            else:
                q = QuestionHit.model_validate(item)
                ref = SourceRef(chunk_id=q.cite_as, source_kind=SourceKind(q.set_kind.value), source_id=q.question_id,
                                title=q.set_title, location=q.problem_label, unit=q.unit, set_id=q.set_id,
                                text=q.question_text)
        except (ValidationError, ValueError):
            continue
        found[ref.chunk_id] = ref
    return found


def parse_novelty(content: str) -> dict[str, NoveltyMatch]:
    try:
        items = json.loads(content)
    except (TypeError, ValueError):
        return {}
    found: dict[str, NoveltyMatch] = {}
    for item in items if isinstance(items, list) else []:
        try:
            match = NoveltyMatch.model_validate(item)
        except ValidationError:
            continue
        found[match.key] = match
    return found


class Nodes:
    """Every node of the graph, sharing one set of dependencies."""

    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps
        self._tools: OrderedDict[str, dict[str, BaseTool]] = OrderedDict()
        self._tools_lock = threading.Lock()

    # ----------------------------------------------------------------------------------------------
    # helpers
    # ----------------------------------------------------------------------------------------------

    @property
    def settings(self) -> Settings:
        return self.deps.settings

    def llm(self, role: Role) -> BaseChatModel:
        return self.deps.llm_factory(role)  # type: ignore[misc]

    def tools(self, state: ExamGenState) -> dict[str, BaseTool]:
        """The generation's tools, built once per generation (tools close over its course and sources)."""
        with self._tools_lock:
            if state.generation_id not in self._tools:
                ctx = ToolContext(course_id=state.course_id, settings=self.settings, kb=self.deps.kb,
                                  sources=state.request.sources,
                                  already_on_exam=tuple(state.request.already_on_exam))
                self._tools[state.generation_id] = self.deps.tool_factory(ctx)
                while len(self._tools) > 64:
                    self._tools.popitem(last=False)
            self._tools.move_to_end(state.generation_id)
            return self._tools[state.generation_id]

    def toolset(self, state: ExamGenState, agent: str) -> list[BaseTool]:
        tools = self.tools(state)
        return [tools[name] for name in AGENT_TOOLSETS[agent]]

    def _structured(self, role: Role, schema, messages, **kwargs):
        return structured_call(self.llm(role), schema, messages, sleep=self.deps.sleep,
                               output_kwargs=structured_output_kwargs(self.settings),
                               wire_schema=structured_schema(self.settings, schema), **kwargs)

    def _units(self, state: ExamGenState) -> list[str]:
        return state.course_profile.units if state.course_profile else []

    # ----------------------------------------------------------------------------------------------
    # load_context
    # ----------------------------------------------------------------------------------------------

    def load_context(self, state: ExamGenState) -> dict[str, Any]:
        if not state.generation_id or not state.course_id or state.request is None:
            raise GraphInputError("generation_id, course_id and request are required on the first invocation")
        summary = self.deps.kb.course_summary(state.course_id)
        if summary is None:
            raise CourseNotFound(state.course_id)
        request = state.request
        warnings: list[str] = []
        catalog, tool_calls = "", 0
        try:
            catalog = truncate(str(self.tools(state)[TOOL_COURSE_CATALOG].invoke({})), 3000)
            tool_calls = 1
        except Exception:  # noqa: BLE001 - the Analyst can work from the counts alone
            log.warning("course_catalog failed during load_context", exc_info=True)
        profile = CourseProfile(
            course_id=summary.course_id, course_code=summary.course_code, course_title=summary.course_title,
            units=list(summary.units), document_count=summary.document_count,
            lecture_chunk_count=summary.lecture_chunk_count, bank_question_count=summary.bank_question_count,
            past_exam_question_count=summary.past_exam_question_count, catalog_summary=catalog)

        update: dict[str, Any] = {
            "course_profile": profile, "hints": self._hints(request, profile), "turn": state.turn + 1,
            "status": "Running", "planner_tool_rounds": 0, "author_tool_rounds": 0, "reviewer_tool_rounds": 0,
            "revision_round": 0, "max_revision_rounds": self.settings.max_revision_rounds,
            "warnings": warnings, "clarification": [], "rejection_reason": None, "error": None,
            "feedback_plan": None, "author_queue": [], "current_problem_key": None,
            "revision_notes": dict.fromkeys(state.revision_notes),          # clear last turn's notes
            "usage": UsageStats(tool_calls=tool_calls),
        }
        if state.pending_feedback is not None:
            update["feedback_history"] = [*state.feedback_history, state.pending_feedback]
        return update

    @staticmethod
    def _hints(request, profile: CourseProfile) -> Hints:
        hints = Hints(valid_units=profile.units)
        hints.unknown_units = [u for u in request.units if canonical_unit(u, profile.units) is None]
        sources = request.sources
        usable = ((sources.use_lectures and profile.lecture_chunk_count > 0)
                  or (sources.use_banks and profile.bank_question_count > 0)
                  or (sources.use_past_exams and profile.past_exam_question_count > 0))
        if not profile.has_material:
            hints.blocking.append("This course has no lecture material or questions yet. Upload lecture notes or "
                                  "question sets first, then ask again.")
        elif not usable:
            hints.blocking.append("The selected sources contain no material. Which sources should the exam use?")
        mix = request.question_mix
        if mix is not None:
            if mix.total == 0:
                hints.contradictions.append("The question mix asks for 0 questions. How many questions of each "
                                            "type should the exam have?")
            elif request.problem_count is not None and request.problem_count > mix.total:
                hints.contradictions.append(f"The request asks for {request.problem_count} problems but only "
                                            f"{mix.total} questions. Should there be fewer problems or more questions?")
            if mix.total and request.duration_minutes and mix.total > 2 * request.duration_minutes:
                hints.contradictions.append(f"{mix.total} questions in {request.duration_minutes} minutes leaves less "
                                            "than 30 seconds per question. Should the exam be longer or shorter?")
        return hints

    # ----------------------------------------------------------------------------------------------
    # Request Analyst
    # ----------------------------------------------------------------------------------------------

    def intake(self, state: ExamGenState) -> dict[str, Any]:
        request, profile, units = state.request, state.course_profile, self._units(state)
        answers_given = bool(state.feedback_history)
        system, human = prompts.ANALYST_INTAKE_SYSTEM, prompts.render_intake(
            request, profile, state.hints, state.feedback_history)
        result = self._structured("analyst", IntakeResult, [SystemMessage(system), HumanMessage(human)],
                                  context={"course_units": units})
        intake = result.value
        must_clarify = state.hints is not None and state.hints.needs_clarification and not answers_given
        if intake.decision == "proceed" and must_clarify:
            intake = IntakeResult(decision="clarify", clarifying_questions=[
                *state.hints.questions(), *intake.clarifying_questions], safety_notes=intake.safety_notes)
        elif intake.decision == "proceed":
            blueprint = apply_request(intake.blueprint or Blueprint(), request, units, answers_given=answers_given)
            try:
                blueprint = Blueprint.model_validate(blueprint.model_dump(), context={"course_units": units})
                intake = intake.model_copy(update={"blueprint": blueprint})
            except ValidationError as exc:
                intake = IntakeResult(decision="clarify", safety_notes=intake.safety_notes, clarifying_questions=[
                    f"The request cannot be planned as given ({describe_error(exc)}). What should change?"])
        return {"intake": intake, "intake_messages": [*_reset(system, human), *result.messages], "usage": result.usage}

    def interpret_feedback(self, state: ExamGenState) -> dict[str, Any]:
        plan = state.plan
        system = prompts.ANALYST_FEEDBACK_SYSTEM
        human = prompts.render_feedback(state.request, plan, state.problem_drafts, state.feedback_history)
        result = self._structured("analyst", FeedbackPlan, [SystemMessage(system), HumanMessage(human)],
                                  context={"problem_keys": plan.keys()})
        feedback: FeedbackPlan = result.value
        update: dict[str, Any] = {"feedback_plan": feedback, "intake_messages": [*_reset(system, human),
                                                                                 *result.messages],
                                  "usage": result.usage}
        if feedback.action == "revise":
            targets = [k for k in plan.keys() if k in feedback.targets()] or plan.keys()
            update.update(author_queue=targets, review_targets=targets)
        return update

    def finish_clarify(self, state: ExamGenState) -> dict[str, Any]:
        if state.hints is not None and state.hints.blocking:
            questions = state.hints.blocking
        elif state.feedback_plan is not None and state.feedback_plan.action == "clarify":
            questions = state.feedback_plan.clarifying_questions
        elif state.intake is not None:
            questions = state.intake.clarifying_questions
        else:
            questions = []
        return {"status": "NeedsClarification", "clarification": _clip_questions(questions), "pending_feedback": None}

    def finish_reject(self, state: ExamGenState) -> dict[str, Any]:
        reason = (state.intake.rejection_reason if state.intake else None) or "The request is out of scope."
        return {"status": "Rejected", "rejection_reason": truncate(reason, 2000), "pending_feedback": None}

    # ----------------------------------------------------------------------------------------------
    # Exam Planner
    # ----------------------------------------------------------------------------------------------

    def _replanning(self, state: ExamGenState) -> bool:
        return state.feedback_plan is not None and state.feedback_plan.action == "replan"

    def _blueprint(self, state: ExamGenState) -> Blueprint | None:
        return state.intake.blueprint if state.intake is not None else None

    def planner_prepare(self, state: ExamGenState) -> dict[str, Any]:
        feedback = current = None
        if self._replanning(state):
            feedback = state.feedback_plan.global_instruction or (state.feedback_history or [""])[-1]
            current = prompts.summarize_draft(state.plan, state.problem_drafts) if state.plan else None
        human = prompts.render_planner_task(state.request, state.course_profile, self._blueprint(state),
                                            feedback=feedback, current=current)
        return {"planner_messages": _reset(prompts.PLANNER_SYSTEM, human), "planner_tool_rounds": 0}

    def planner(self, state: ExamGenState) -> dict[str, Any]:
        step = agent_step(self.llm("planner"), self.toolset(state, "planner"), state.planner_messages,
                          sleep=self.deps.sleep)
        return {"planner_messages": [step.message], "usage": step.usage}

    def plan_finalize(self, state: ExamGenState) -> dict[str, Any]:
        request, units = state.request, self._units(state)
        replanning = self._replanning(state)
        blueprint = self._blueprint(state)
        closing = dangling_tool_calls(state.planner_messages)
        ask = HumanMessage(prompts.planner_finalize_instruction(request, None if replanning else blueprint))
        context = {"request": request, "course_units": units}
        if not replanning and blueprint is not None:
            context["blueprint"] = blueprint            # a replan follows the instructor's newest instruction
        result = self._structured("planner", ExamPlan, [*state.planner_messages, *closing, ask], context=context,
                                  normalize=lambda p: normalize_plan(p, request, units))
        plan: ExamPlan = result.value
        update: dict[str, Any] = {
            "plan": plan, "author_queue": plan.keys(), "review_targets": plan.keys(),
            "planner_messages": [*closing, ask, *result.messages], "usage": result.usage,
        }
        if state.problem_drafts or state.review is not None:          # a new structure starts from scratch
            update.update(problem_drafts=dict.fromkeys(state.problem_drafts), review=None, revision_round=0,
                          novelty_results=dict.fromkeys(state.novelty_results))
        return update

    # ----------------------------------------------------------------------------------------------
    # Question Author
    # ----------------------------------------------------------------------------------------------

    def _author_instructions(self, state: ExamGenState, key: str) -> list[str]:
        feedback = state.feedback_plan
        if feedback is None or feedback.action != "revise":
            return []
        found = [c.instruction for c in feedback.change_requests if c.problem_key == key]
        if feedback.global_instruction:
            found.append(feedback.global_instruction)
        return found

    def _sources_for(self, state: ExamGenState, chunk_ids: list[str]) -> list[SourceRef]:
        refs = [state.sources_seen[c] for c in dict.fromkeys(chunk_ids) if c in state.sources_seen]
        return refs[:MAX_SOURCES_IN_PROMPT]

    def author_prepare(self, state: ExamGenState) -> dict[str, Any]:
        key, rest = state.author_queue[0], state.author_queue[1:]
        problem = state.plan.problem(key)
        notes = state.revision_notes.get(key, [])
        instructions = self._author_instructions(state, key)
        previous = state.problem_drafts.get(key) if (notes or instructions) else None
        cited = [c for q in previous.questions for c in q.citation_chunk_ids] if previous else []
        sources = self._sources_for(state, [*cited, *problem.source_hints])
        human = prompts.render_author_task(state.request, state.plan, problem, sources=sources,
                                           revision_notes=notes, instructions=instructions, previous=previous,
                                           allow_type_changes=bool(instructions))
        return {"current_problem_key": key, "author_queue": rest, "author_tool_rounds": 0,
                "author_messages": _reset(prompts.AUTHOR_SYSTEM, human)}

    def author(self, state: ExamGenState) -> dict[str, Any]:
        step = agent_step(self.llm("author"), self.toolset(state, "author"), state.author_messages,
                          sleep=self.deps.sleep)
        return {"author_messages": [step.message], "usage": step.usage}

    def author_finalize(self, state: ExamGenState) -> dict[str, Any]:
        request, key = state.request, state.current_problem_key
        problem = state.plan.problem(key)
        allow_type_changes = bool(self._author_instructions(state, key))
        closing = dangling_tool_calls(state.author_messages)
        ask = HumanMessage(prompts.author_finalize_instruction(problem, allow_type_changes))
        context = {
            "slots": problem.question_slots, "allow_multiple_correct": request.allow_multiple_correct,
            "allow_all_none_of_above": bool(_ALL_NONE_OF_ABOVE_ASKED.search(request.instructions)),
            "reuse_allowed": request.reuse_mode == ReuseMode.AllowBankReuse,
            "known_citations": set(state.sources_seen),
            "known_bank_ids": {r.source_id for r in state.sources_seen.values() if r.source_kind == SourceKind.Bank},
            "allow_type_changes": allow_type_changes,
        }
        try:
            result = self._structured("author", ProblemDraft, [*state.author_messages, *closing, ask], context=context,
                                      normalize=lambda d: normalize_problem(d, key, problem.question_slots))
        except AgentOutputError as exc:
            kept = "the previous version is kept" if key in state.problem_drafts else "it is left out of the draft"
            log.warning("author_finalize failed for %s: %s", key, exc.error)
            return {"author_messages": [*closing, ask, *exc.messages], "usage": exc.usage,
                    "warnings": [*state.warnings, f"Problem {key} could not be written ({exc.error[:300]}); {kept}."]}
        draft: ProblemDraft = result.value
        update: dict[str, Any] = {"problem_drafts": {key: draft}, "author_messages": [*closing, ask, *result.messages],
                                  "usage": result.usage}
        if allow_type_changes:                    # keep the plan's slots in step with an instructor-requested type
            plan = state.plan.model_copy(deep=True)
            for q in draft.questions:
                plan.problem(key).question_slots[q.slot_index].question_type = q.question_type
            update["plan"] = plan
        return update

    # ----------------------------------------------------------------------------------------------
    # Quality Reviewer
    # ----------------------------------------------------------------------------------------------

    def _targets(self, state: ExamGenState) -> list[str]:
        return [k for k in state.review_targets if k in state.problem_drafts]

    def _target_questions(self, state: ExamGenState) -> list[tuple[str, Any]]:
        return [(question_key(k, q.slot_index), q) for k in self._targets(state)
                for q in state.problem_drafts[k].questions]

    def reviewer_prepare(self, state: ExamGenState) -> dict[str, Any]:
        targets = self._targets(state)
        cited = [c for k in targets for q in state.problem_drafts[k].questions for c in q.citation_chunk_ids]
        human = prompts.render_reviewer_task(state.request, state.plan, state.problem_drafts, targets,
                                             self._sources_for(state, cited), state.revision_round)
        stale = {qk: None for qk, _ in self._target_questions(state) if qk in state.novelty_results}
        return {"reviewer_messages": _reset(prompts.REVIEWER_SYSTEM, human), "reviewer_tool_rounds": 0,
                "novelty_results": stale}

    def reviewer(self, state: ExamGenState) -> dict[str, Any]:
        if not self._targets(state):
            return {"reviewer_messages": [AIMessage("Nothing to review.")]}
        step = agent_step(self.llm("reviewer"), self.toolset(state, "reviewer"), state.reviewer_messages,
                          sleep=self.deps.sleep)
        return {"reviewer_messages": [step.message], "usage": step.usage}

    def _novelty_for_targets(self, state: ExamGenState) -> tuple[dict[str, NoveltyMatch], int]:
        """Novelty of the questions under review, checked on their actual text.

        The Reviewer chooses the texts it sends to check_novelty, so its results are only a fallback: the
        integrity rule is enforced on what the author wrote.
        """
        questions = self._target_questions(state)
        found = {qk: state.novelty_results[qk] for qk, _ in questions if qk in state.novelty_results}
        items = [NoveltyItem(key=qk, text=novelty_text(q)).model_dump() for qk, q in questions]
        if not items:
            return found, 0
        try:
            content = self.tools(state)[TOOL_CHECK_NOVELTY].invoke({"items": items})
            found.update(parse_novelty(str(content)))
        except Exception:  # noqa: BLE001 - assemble checks again; the review proceeds
            log.warning("check_novelty failed in review_finalize", exc_info=True)
        return found, 1

    def _novelty_findings(self, state: ExamGenState, novelty: dict[str, NoveltyMatch]) -> dict[str, list[str]]:
        """Integrity rules the Reviewer must report: question key -> findings."""
        reuse = state.request.reuse_mode == ReuseMode.AllowBankReuse
        findings: dict[str, list[str]] = {}
        for qk, q in self._target_questions(state):
            match = novelty.get(qk)
            if match is None:
                continue
            declared_reuse = reuse and q.source_question_id and match.closest_source_id == q.source_question_id \
                and match.closest_source_kind == SourceKind.Bank
            if match.verdict == NoveltyVerdict.TooSimilar and not declared_reuse:
                findings.setdefault(qk, []).append(
                    f"{qk} is TooSimilar ({match.max_similarity:.2f}) to {match.closest_source_kind} question "
                    f"{match.closest_source_id}: write a genuinely new question")
            if match.duplicate_of and (match.duplicate_similarity or 0) >= self.settings.novelty_too_similar:
                findings.setdefault(qk, []).append(
                    f"{qk} nearly duplicates {match.duplicate_of} ({match.duplicate_similarity:.2f}): make it different")
        return findings

    def review_finalize(self, state: ExamGenState) -> dict[str, Any]:
        targets = self._targets(state)
        if not targets:
            return {}
        novelty, extra_calls = self._novelty_for_targets(state)
        findings = self._novelty_findings(state, novelty)
        closing = dangling_tool_calls(state.reviewer_messages)
        ask = HumanMessage(prompts.reviewer_finalize_instruction(
            targets, [f for found in findings.values() for f in found]))
        update: dict[str, Any] = {"novelty_results": novelty}
        try:
            result = self._structured("reviewer", ReviewReport, [*state.reviewer_messages, *closing, ask],
                                      context={"targets": targets}, normalize=normalize_review)
        except AgentOutputError as exc:
            log.warning("review_finalize failed: %s", exc.error)
            update.update(reviewer_messages=[*closing, ask, *exc.messages],
                          usage=_add_usage(exc.usage, UsageStats(tool_calls=extra_calls)), review=None,
                          warnings=[*state.warnings, "The quality review could not be completed "
                                                     f"({exc.error[:300]})."])
            return update
        report = self._enforce(result.value, findings)
        merged = merge_review(state.review, report, [k for k in state.plan.keys() if k in state.problem_drafts])
        update.update(review=merged, quality_score=float(merged.overall_score),
                      reviewer_messages=[*closing, ask, *result.messages],
                      usage=_add_usage(result.usage, UsageStats(tool_calls=extra_calls)))
        return update

    @staticmethod
    def _enforce(report: ReviewReport, findings: dict[str, list[str]]) -> ReviewReport:
        """Novelty findings are Errors whatever the model said (plan §10.3: TooSimilar → revise)."""
        report = report.model_copy(deep=True)
        for qk, messages in findings.items():
            problem = report.get(qk.split("q")[0])
            if problem is None:
                continue
            for message in messages:
                if not any(i.question_key == qk and i.category == "Novelty" and i.severity == "Error"
                           for i in problem.issues):
                    problem.issues.insert(0, ReviewIssue(question_key=qk, severity="Error", category="Novelty",
                                                         message=truncate(message, 1000)))
        return normalize_review(report)

    def queue_revisions(self, state: ExamGenState) -> dict[str, Any]:
        flagged = [k for k in state.review.flagged() if k in state.problem_drafts]
        notes: dict[str, list[str]] = {}
        for key in flagged:
            problem = state.review.get(key)
            notes[key] = [f"{i.question_key or key} [{i.severity}, {i.category}]: {i.message}"
                          + (f" Fix: {i.suggested_fix}" if i.suggested_fix else "")
                          for i in problem.issues if i.severity != "Info"] or ["Improve the problem."]
        return {"author_queue": flagged, "review_targets": flagged, "revision_notes": notes,
                "revision_round": state.revision_round + 1}

    # ----------------------------------------------------------------------------------------------
    # assemble
    # ----------------------------------------------------------------------------------------------

    def assemble(self, state: ExamGenState) -> dict[str, Any]:
        tools = self.tools(state)
        calls = 0

        def check_novelty(items: list[NoveltyItem]) -> list[NoveltyMatch]:
            nonlocal calls
            calls += 1
            content = tools[TOOL_CHECK_NOVELTY].invoke({"items": [i.model_dump() for i in items]})
            return list(parse_novelty(str(content)).values())

        def find_source(text: str, unit: str | None) -> SourceRef | None:
            nonlocal calls
            calls += 1
            content = tools[TOOL_SEARCH_LECTURES].invoke({"query": text[:500], "unit": unit, "k": 1})
            found = parse_sources(TOOL_SEARCH_LECTURES, str(content))
            return next(iter(found.values()), None)

        inputs = AssembleInputs(
            request=state.request, plan=state.plan,
            drafts={k: v for k, v in state.problem_drafts.items() if k in state.plan.keys()},
            course_units=self._units(state), sources=state.sources_seen, settings=self.settings,
            review=state.review, blueprint=self._blueprint(state), revision_round=state.revision_round,
            warnings=state.warnings)
        try:
            out = assemble_draft(inputs, check_novelty=check_novelty, find_source=find_source,
                                 bank_lookup=lambda ids: self.deps.kb.get_questions(state.course_id, ids))
        except AssembleError as exc:
            return {"status": "Failed", "error": str(exc), "pending_feedback": None,
                    "usage": UsageStats(tool_calls=calls)}
        return {"draft": out.draft, "report": out.report, "draft_version": state.draft_version + 1,
                "status": "Completed", "pending_feedback": None, "warnings": out.warnings,
                "sources_seen": out.new_sources, "usage": UsageStats(tool_calls=calls)}


# --------------------------------------------------------------------------------------------------
# Tool execution
# --------------------------------------------------------------------------------------------------


def make_tool_node(nodes: Nodes, channel: str, counter: str, agent: str) -> Callable[[ExamGenState], dict[str, Any]]:
    """Run the tool calls of the last AIMessage on ``channel`` (plan §8, tool execution node).

    Each call becomes a ToolMessage; an exception becomes an error ToolMessage the agent can react to.
    Search results are recorded as citable sources and novelty results by question key.
    """

    def run(state: ExamGenState) -> dict[str, Any]:
        messages = getattr(state, channel)
        last = messages[-1] if messages else None
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        allowed = {t.name: t for t in nodes.toolset(state, agent)}
        results: list[ToolMessage] = []
        sources: dict[str, SourceRef] = {}
        novelty: dict[str, NoveltyMatch] = {}
        for call in calls:
            name, call_id = call["name"], call["id"]
            tool = allowed.get(name)
            if tool is None:
                results.append(ToolMessage(content=json.dumps({"error": f"Unknown tool {name}. Use one of: "
                                                                        f"{', '.join(allowed)}."}),
                                           tool_call_id=call_id, name=name, status="error"))
                continue
            try:
                content = str(tool.invoke(call.get("args") or {}))
            except ValidationError as exc:
                results.append(ToolMessage(content=json.dumps({"error": f"Invalid arguments: {describe_error(exc)}"}),
                                           tool_call_id=call_id, name=name, status="error"))
                continue
            except Exception as exc:  # noqa: BLE001 - surfaced to the agent, details to the log
                log.warning("tool %s failed: %s", name, type(exc).__name__, exc_info=True)
                results.append(ToolMessage(content=json.dumps({"error": f"{name} failed ({type(exc).__name__}). "
                                                                        "Try different arguments or continue."}),
                                           tool_call_id=call_id, name=name, status="error"))
                continue
            results.append(ToolMessage(content=content, tool_call_id=call_id, name=name, status="success"))
            sources.update(parse_sources(name, content))
            if name == TOOL_CHECK_NOVELTY:
                novelty.update(parse_novelty(content))
        update: dict[str, Any] = {channel: results, counter: getattr(state, counter) + 1,
                                  "usage": UsageStats(tool_calls=len(calls))}
        if sources:
            update["sources_seen"] = sources
        if novelty:
            update["novelty_results"] = novelty
        return update

    run.__name__ = f"{agent}_tools"
    return run
