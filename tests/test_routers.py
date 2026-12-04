"""Every branch of every router, from hand-made states (no LLM, no graph)."""

import pytest

from examgen.graph import routers as r
from examgen.graph.schemas import Blueprint, ExamPlan, FeedbackPlan, IntakeResult, ProblemReview, ReviewReport
from examgen.graph.state import ExamGenState, Hints
from tests.fakes import ai_text, ai_tools, tool_call
from tests.test_contract import load as load_fixture

PLAN = ExamPlan.model_validate({"exam_title": "Quiz", "problems": [{
    "key": "p1", "title": "T", "unit": "Normalization", "question_slots": [{
        "question_type": "Mcq", "difficulty": "Easy", "bloom_level": "Apply", "marks": 10,
        "estimated_minutes": 5, "focus": "f"}]}]})


def state(**fields) -> ExamGenState:
    return ExamGenState(**fields)


def a_draft():
    from examgen.contract import ExamDraft

    return ExamDraft.model_validate(load_fixture("generation.completed.json")["draft"])


def test_route_entry():
    assert r.route_entry(state()) == r.INTAKE
    assert r.route_entry(state(hints=Hints(blocking=["The course has no material yet."]))) == r.FINISH_CLARIFY
    assert r.route_entry(state(hints=Hints(unknown_units=["X"]))) == r.INTAKE          # the Analyst clarifies
    assert r.route_entry(state(pending_feedback="harder", plan=PLAN, draft=a_draft())) == r.INTERPRET_FEEDBACK
    # answers to clarifying questions (no draft yet) go back to intake
    assert r.route_entry(state(pending_feedback="use Normalization")) == r.INTAKE
    assert r.route_entry(state(pending_feedback="again", plan=PLAN)) == r.INTAKE


@pytest.mark.parametrize("intake,expected", [
    (IntakeResult(decision="proceed", blueprint=Blueprint()), r.PLANNER_PREPARE),
    (IntakeResult(decision="clarify", clarifying_questions=["Which unit?"]), r.FINISH_CLARIFY),
    (IntakeResult(decision="reject", rejection_reason="Off topic."), r.FINISH_REJECT),
    (None, r.FINISH_CLARIFY),
])
def test_route_after_intake(intake, expected):
    assert r.route_after_intake(state(intake=intake)) == expected


def test_route_tools_follows_tool_calls_within_the_budget():
    route = r.route_tools("planner_messages", "planner_tool_rounds", 4)
    calling = [ai_tools(tool_call("course_catalog", {}, "c1"))]
    assert route(state(planner_messages=calling)) == "tools"
    assert route(state(planner_messages=calling, planner_tool_rounds=4)) == "done"
    assert route(state(planner_messages=[ai_text("ready")])) == "done"
    assert route(state()) == "done"
    assert route.__name__ == "route_planner_tools"


def test_route_after_tools_stops_when_the_budget_is_spent():
    route = r.route_after_tools("author_tool_rounds", 3)
    assert route(state(author_tool_rounds=2)) == "agent"
    assert route(state(author_tool_rounds=3)) == "done"


def test_route_after_author():
    assert r.route_after_author(state(author_queue=["p2"])) == r.AUTHOR_PREPARE
    assert r.route_after_author(state()) == r.REVIEWER_PREPARE


def review(*verdicts: str) -> ReviewReport:
    problems = [ProblemReview(problem_key=f"p{i + 1}", verdict=v) for i, v in enumerate(verdicts)]
    return ReviewReport(approved=all(v == "pass" for v in verdicts), overall_score=70, problems=problems)


@pytest.mark.parametrize("fields,expected", [
    ({"review": review("pass", "pass")}, r.ASSEMBLE),
    ({"review": review("pass", "revise")}, r.QUEUE_REVISIONS),
    ({"review": review("revise"), "revision_round": 1}, r.QUEUE_REVISIONS),
    ({"review": review("revise"), "revision_round": 2}, r.ASSEMBLE),                   # out of rounds
    ({"review": review("revise"), "revision_round": 0, "max_revision_rounds": 0}, r.ASSEMBLE),
    ({"review": None}, r.ASSEMBLE),                                                       # review failed
])
def test_route_after_review(fields, expected):
    assert r.route_after_review(state(**fields)) == expected


@pytest.mark.parametrize("fields,expected", [
    ({"feedback_plan": FeedbackPlan(action="revise", target_problem_keys=["p1"]), "author_queue": ["p1"]},
     r.AUTHOR_PREPARE),
    ({"feedback_plan": FeedbackPlan(action="replan", global_instruction="Three problems")}, r.PLANNER_PREPARE),
    ({"feedback_plan": FeedbackPlan(action="clarify", clarifying_questions=["Which problem?"])}, r.FINISH_CLARIFY),
    ({"feedback_plan": None}, r.FINISH_CLARIFY),
])
def test_route_after_feedback(fields, expected):
    assert r.route_after_feedback(state(**fields)) == expected
