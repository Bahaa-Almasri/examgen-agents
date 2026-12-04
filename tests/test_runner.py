"""The generation runner: background turns, concurrency cap, conflicts, safe failures, progress and traces."""

from __future__ import annotations

import threading
import time

import pytest

from examgen.config import Settings
from examgen.contract import Generation, GenerationStatus, MessageTrace
from examgen.llm import LLMConfigError
from examgen.ports import CourseNotFound
from examgen.runtime.runner import (
    GenerationBusy,
    GenerationConflict,
    GenerationNotFound,
    GenerationRunner,
    StepEvent,
    node_agent,
    safe_error,
)
from tests.fakes import FakeToolbox, ScriptedLLM, ai_text, seeded_kb
from tests.test_graph import REQUEST, happy_script, problem, proceed, review, true_false


def make_runner(script, **settings) -> tuple[GenerationRunner, ScriptedLLM]:
    llm = ScriptedLLM(list(script))
    runner = GenerationRunner(Settings(_env_file=None, **settings), seeded_kb(), llm_factory=lambda role: llm,
                              tool_factory=FakeToolbox().factory, sleep=lambda s: None)
    return runner, llm


def wait_until(runner: GenerationRunner, gid: str, done, timeout: float = 10.0) -> Generation:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        generation = runner.get(gid)
        if done(generation):
            return generation
        time.sleep(0.01)
    raise AssertionError(f"timed out; last status {runner.get(gid).status}")


def finished(generation: Generation) -> bool:
    return generation.status != GenerationStatus.Running


def test_run_sync_returns_a_contract_valid_generation_with_progress_usage_and_events():
    runner, llm = make_runner(happy_script())
    events: list[StepEvent] = []
    generation = runner.run_sync(REQUEST, on_step=events.append)
    assert generation.status == "Completed" and generation.turn == 1 and generation.draft_version == 1
    assert Generation.model_validate(generation.to_json_dict()) == generation          # wire round trip
    progress = generation.progress
    assert progress.current_step is None and progress.problems_done == progress.problems_total == 2
    assert progress.completed_steps[:3] == ["load_context", "intake", "planner_prepare"]
    assert len(progress.completed_steps) == len(set(progress.completed_steps))
    assert generation.usage.llm_calls == 13 and generation.usage.tool_calls > 0
    assert [e.node for e in events] == runner.state(generation.generation_id).step_log
    assert all(e.checkpoint_id for e in events) and events[-1].next == ()
    assert events[3].node == "planner" and events[3].next == ("planner_tools",)
    assert events[0].state.course_profile.course_code == "DB101"


def test_message_trace_groups_messages_by_agent():
    runner, _ = make_runner(happy_script())
    gid = runner.run_sync(REQUEST).generation_id
    trace = runner.messages(gid)
    assert MessageTrace.model_validate(trace.to_json_dict()) == trace
    by_agent = {a.agent: a.messages for a in trace.agents}
    assert [m.type for m in by_agent["RequestAnalyst"]] == ["SystemMessage", "HumanMessage", "AIMessage"]
    planner = by_agent["ExamPlanner"]
    calls = [m for m in planner if m.tool_calls]
    assert calls[0].tool_calls[0].name == "course_catalog" and calls[0].node == "planner"
    results = [m for m in planner if m.type == "ToolMessage"]
    assert results[0].tool_call_id == "c1" and results[0].status == "success" and results[0].node == "planner_tools"
    # the author's channel is reset per problem, but the trace keeps both problems
    assert sum(1 for m in by_agent["QuestionAuthor"] if m.type == "SystemMessage") == 2
    assert by_agent["QualityReviewer"]


def test_feedback_sync_continues_the_same_thread():
    runner, llm = make_runner(happy_script())
    gid = runner.run_sync(REQUEST).generation_id
    llm.script += [{"action": "revise", "target_problem_keys": ["p2"],
                    "change_requests": [{"problem_key": "p2", "instruction": "Clearer wording."}]},
                   ai_text("Rewriting."), problem("p2", true_false()), ai_text("Checked."), review(("p2", "pass"))]
    generation = runner.feedback_sync(gid, "Reword problem 2.")
    assert generation.status == "Completed" and generation.turn == 2 and generation.draft_version == 2
    assert runner.messages(gid).turn == 2
    assert runner.state(gid).feedback_history == ["Reword problem 2."]
    assert len(runner.history(gid)) > 20


def test_background_runs_are_capped_and_show_the_previous_draft_while_revising():
    gate = threading.Event()

    def blocked_intake(messages):
        gate.wait(10)
        return proceed()

    runner, llm = make_runner([blocked_intake, *happy_script()[1:]], max_concurrent_generations=1)
    try:
        first = runner.start(REQUEST)
        assert first.status == "Running" and first.turn == 1 and first.draft is None
        with pytest.raises(GenerationBusy) as busy:
            runner.start(REQUEST)
        assert busy.value.retry_after > 0
        with pytest.raises(GenerationConflict):
            runner.feedback(first.generation_id, "too early")
        gate.set()
        done = wait_until(runner, first.generation_id, finished)
        assert done.status == "Completed"

        gate.clear()

        def blocked_feedback(messages):
            gate.wait(10)
            return {"action": "clarify", "clarifying_questions": ["Which problem?"]}

        llm.script.append(blocked_feedback)
        running = runner.feedback(first.generation_id, "Change something.")
        assert running.status == "Running" and running.turn == 2
        assert running.draft is not None and running.draft_version == 1               # previous draft visible
        gate.set()
        asked = wait_until(runner, first.generation_id, finished)
        assert asked.status == "NeedsClarification" and asked.draft is None
        assert asked.clarification.questions == ["Which problem?"]
    finally:
        gate.set()
        runner.shutdown()


def test_unknown_course_and_generation():
    runner, _ = make_runner([])
    with pytest.raises(CourseNotFound):
        runner.start(REQUEST.model_copy(update={"course_id": "nope"}))
    with pytest.raises(GenerationNotFound):
        runner.get("gen_" + "0" * 32)
    with pytest.raises(GenerationNotFound):
        runner.feedback("gen_" + "0" * 32, "x")


def test_failures_become_failed_with_safe_messages():
    runner, _ = make_runner([RuntimeError("secret path C:/x/y.db exploded")])
    failed = runner.run_sync(REQUEST)
    assert failed.status == "Failed" and failed.error == "Internal error while generating the exam."
    assert "secret" not in failed.to_json_dict().__repr__()
    with pytest.raises(GenerationConflict):
        runner.feedback_sync(failed.generation_id, "retry")

    def no_key(role):
        raise LLMConfigError("GOOGLE_API_KEY is not set. Put your Gemini API key in .env (see README).")

    runner = GenerationRunner(Settings(_env_file=None), seeded_kb(), llm_factory=no_key,
                              tool_factory=FakeToolbox().factory)
    failed = runner.run_sync(REQUEST)
    assert failed.status == "Failed" and failed.error.startswith("GOOGLE_API_KEY is not set")


def test_a_turn_past_the_timeout_stops_at_the_next_step():
    ticks = iter(range(0, 10_000, 400))
    llm = ScriptedLLM(happy_script())
    runner = GenerationRunner(Settings(_env_file=None), seeded_kb(), llm_factory=lambda role: llm,
                              tool_factory=FakeToolbox().factory, clock=lambda: next(ticks), timeout_seconds=600)
    failed = runner.run_sync(REQUEST)
    assert failed.status == "Failed" and "longer than 10 minutes" in failed.error
    assert llm.remaining > 0                                       # it stopped early


def test_safe_error_and_node_agent_helpers():
    assert safe_error(ValueError("internal detail")) == "Internal error while generating the exam."
    assert node_agent("author_tools") == "QuestionAuthor" and node_agent("assemble") is None
