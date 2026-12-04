"""Graph state reducers and checkpointing, and the agents' structured-output schemas and rules."""

import warnings

import pytest
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from pydantic import ValidationError

from examgen.contract import GenerationRequest
from examgen.graph.schemas import (
    Blueprint,
    DraftedOption,
    DraftedQuestion,
    ExamPlan,
    FeedbackPlan,
    IntakeResult,
    PlannedProblem,
    ProblemDraft,
    ProblemReview,
    QuestionSlot,
    ReviewIssue,
    ReviewReport,
    apply_request,
    canonical_unit,
    distribute_marks,
    merge_review,
    normalize_plan,
    normalize_problem,
    normalize_review,
    plan_warnings,
    problem_warnings,
)
from examgen.graph.state import ExamGenState, Hints, UsageStats, add_usage, checkpoint_types, merge_dict

UNITS = ["ER Modeling", "Normalization", "SQL Joins & Aggregation"]
REQUEST = GenerationRequest.model_validate({
    "courseId": "db101", "examType": "Quiz", "durationMinutes": 20, "totalMarks": 10,
    "problemCount": 2, "questionMix": {"mcq": 2, "trueFalse": 1, "freeForm": 1},
    "difficultyMix": {"easy": 0.5, "medium": 0.5, "hard": 0}, "units": ["normalization", "er modeling"],
})


def slot(qtype="Mcq", difficulty="Easy", marks=2.5, minutes=3):
    return QuestionSlot(question_type=qtype, difficulty=difficulty, bloom_level="Apply", marks=marks,
                        estimated_minutes=minutes, focus="Decompose a relation into BCNF")


def plan(**changes) -> ExamPlan:
    base = ExamPlan(exam_title="Quiz 3", problems=[
        PlannedProblem(key="a", title="Keys", unit="normalization",
                       question_slots=[slot("Mcq", "Easy"), slot("TrueFalse", "Easy")]),
        PlannedProblem(key="b", title="BCNF", unit="ER modeling",
                       question_slots=[slot("Mcq", "Medium"), slot("FreeForm", "Medium")]),
    ])
    return base.model_copy(update=changes)


def mcq(slot_index=0, correct=(0,), texts=("A → B", "B → C", "C → A"), **changes) -> DraftedQuestion:
    data = dict(slot_index=slot_index, question_type="Mcq", question_text="Which dependency holds?",
                options=[DraftedOption(text=t, is_correct=i in correct) for i, t in enumerate(texts)],
                unit="Normalization", difficulty="Easy", bloom_level="Apply", marks=2.5, estimated_minutes=3,
                citation_chunk_ids=["lec-05#0012"])
    return DraftedQuestion.model_validate({**data, **changes})


def free_form(slot_index=1, **changes) -> DraftedQuestion:
    data = dict(slot_index=slot_index, question_type="FreeForm", question_text="Decompose R into BCNF.",
                correct_answer="R1(A, B), R2(A, C)", answer_format="2 marks: correct split. 0.5 marks: lossless.",
                answer_space_lines=8, unit="Normalization", difficulty="Medium", bloom_level="Apply", marks=2.5,
                estimated_minutes=6, citation_chunk_ids=["lec-05#0012"])
    return DraftedQuestion.model_validate({**data, **changes})


# --------------------------------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------------------------------


def test_merge_dict_replaces_and_deletes():
    assert merge_dict({"p1": 1, "p2": 2}, {"p2": 3, "p3": 4}) == {"p1": 1, "p2": 3, "p3": 4}
    assert merge_dict({"p1": 1, "p2": 2}, {"p1": None, "zz": None}) == {"p2": 2}
    assert merge_dict(None, {"a": 1}) == {"a": 1}


def test_add_usage_sums_models_and_dicts():
    total = add_usage(UsageStats(llm_calls=1, input_tokens=10), {"llm_calls": 2, "tool_calls": 3})
    assert total == UsageStats(llm_calls=3, tool_calls=3, input_tokens=10)


def test_every_state_field_has_a_default():
    state = ExamGenState()
    assert state.status == "Running" and state.turn == 0 and state.problem_drafts == {}
    assert ExamGenState.from_values(state.model_dump()) == state


def test_hints_turn_into_clarifying_questions():
    hints = Hints(unknown_units=["Indexing"], valid_units=UNITS, contradictions=["40 questions in 10 minutes?"])
    assert hints.needs_clarification and not Hints().needs_clarification
    questions = hints.questions()
    assert "'Indexing'" in questions[0] and "ER Modeling" in questions[0]
    assert questions[1] == "40 questions in 10 minutes?"


def draft_p1() -> ProblemDraft:
    return ProblemDraft(key="p1", questions=[mcq()])


def test_state_works_as_a_checkpointed_langgraph_state():
    """Reducers, message resets and nested Pydantic models survive checkpoints across turns."""

    def first(state: ExamGenState) -> dict:
        assert isinstance(state, ExamGenState)
        return {"turn": state.turn + 1, "plan": plan(), "problem_drafts": {"p1": draft_p1(), "p2": draft_p1()},
                "author_messages": [SystemMessage("sys"), HumanMessage("write p1"), AIMessage("done")],
                "usage": UsageStats(llm_calls=1), "step_log": ["first"]}

    def second(state: ExamGenState) -> dict:
        return {"problem_drafts": {"p2": None},
                "author_messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), HumanMessage("write p2")],
                "usage": UsageStats(llm_calls=2, tool_calls=1), "step_log": ["second"]}

    builder = StateGraph(ExamGenState)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    serde = JsonPlusSerializer(allowed_msgpack_modules=checkpoint_types())
    graph = builder.compile(checkpointer=MemorySaver(serde=serde))
    config = {"configurable": {"thread_id": "t1"}}

    with warnings.catch_warnings():
        warnings.simplefilter("error")                 # an unregistered type would warn on deserialization
        graph.invoke({"generation_id": "g", "course_id": "db101", "request": REQUEST}, config)
        graph.invoke({"pending_feedback": "again"}, config)
        state = ExamGenState.from_values(graph.get_state(config).values)

    assert state.turn == 2 and state.pending_feedback == "again" and state.request == REQUEST
    assert set(state.problem_drafts) == {"p1"} and isinstance(state.problem_drafts["p1"], ProblemDraft)
    assert [m.content for m in state.author_messages] == ["write p2"]
    assert state.usage == UsageStats(llm_calls=6, tool_calls=2)
    assert state.step_log == ["first", "second", "first", "second"]


def test_checkpoint_allow_list_covers_state_models():
    types = checkpoint_types()
    for entry in [("examgen.graph.schemas", "ProblemDraft"), ("examgen.contract", "ExamDraft"),
                  ("examgen.contract", "QuestionType"), ("examgen.tools.base", "NoveltyMatch"),
                  ("examgen.graph.state", "SourceRef")]:
        assert entry in types


# --------------------------------------------------------------------------------------------------
# Schemas: Gemini-friendly shape
# --------------------------------------------------------------------------------------------------

LLM_SCHEMAS = [IntakeResult, FeedbackPlan, ExamPlan, ProblemDraft, ReviewReport]


def _depth(schema: dict, defs: dict, seen=()) -> int:
    deepest = 1
    for prop in schema.get("properties", {}).values():
        for ref in _refs(prop):
            name = ref.rsplit("/", 1)[-1]
            if name not in seen:
                deepest = max(deepest, 1 + _depth(defs[name], defs, (*seen, name)))
    return deepest


def _refs(node) -> list[str]:
    if isinstance(node, dict):
        found = [node["$ref"]] if "$ref" in node else []
        return found + [r for value in node.values() for r in _refs(value)]
    if isinstance(node, list):
        return [r for value in node for r in _refs(value)]
    return []


@pytest.mark.parametrize("model", LLM_SCHEMAS, ids=lambda m: m.__name__)
def test_llm_schemas_are_gemini_friendly(model):
    schema = model.model_json_schema()
    defs = schema.get("$defs", {})
    objects = [schema, *defs.values()]
    for obj in objects:
        for name, prop in obj["properties"].items():
            assert prop.get("description"), f"{obj['title']}.{name} has no description"
            assert "additionalProperties" not in prop, f"{obj['title']}.{name} is a dict"
            assert "oneOf" not in prop
            for option in prop.get("anyOf", []):          # only Optional[...] unions
                assert option.get("type") == "null" or option is prop["anyOf"][0]
    assert _depth(schema, defs) <= 3


# --------------------------------------------------------------------------------------------------
# Request Analyst
# --------------------------------------------------------------------------------------------------


def test_canonical_unit_ignores_case_and_spacing():
    assert canonical_unit("  sql joins &  aggregation", UNITS) == "SQL Joins & Aggregation"
    assert canonical_unit("Indexing", UNITS) is None


def test_blueprint_rules():
    with pytest.raises(ValidationError, match="all three question counts"):
        Blueprint(mcq_count=2)
    with pytest.raises(ValidationError, match="sum to 1"):
        Blueprint(easy_fraction=0.5, medium_fraction=0.2, hard_fraction=0.2)
    with pytest.raises(ValidationError, match="1-40"):
        Blueprint(mcq_count=0, true_false_count=0, free_form_count=0)
    with pytest.raises(ValidationError, match="3 problems need"):
        Blueprint(problem_count=3, mcq_count=1, true_false_count=1, free_form_count=0)
    with pytest.raises(ValidationError, match="unknown unit"):
        Blueprint.model_validate({"units": ["Indexing"]}, context={"course_units": UNITS})
    bp = Blueprint.model_validate({"units": ["normalization"]}, context={"course_units": UNITS})
    assert bp.units == ["Normalization"]
    assert Blueprint(units=["Indexing"]).units == ["Indexing"]          # no context: not checked


def test_intake_result_rules():
    with pytest.raises(ValidationError, match="needs a blueprint"):
        IntakeResult(decision="proceed")
    with pytest.raises(ValidationError, match="clarifying question"):
        IntakeResult(decision="clarify", clarifying_questions=["  "])
    with pytest.raises(ValidationError, match="rejection_reason"):
        IntakeResult(decision="reject")
    assert IntakeResult(decision="reject", rejection_reason="Not an exam request.").blueprint is None


def test_apply_request_fixes_what_the_request_fixes():
    proposed = Blueprint(units=["ER Modeling"], problem_count=3, mcq_count=4, true_false_count=0,
                         free_form_count=1, emphasis=["proofs"])
    bp = apply_request(proposed, REQUEST, UNITS)
    assert bp.units == ["Normalization", "ER Modeling"] and bp.problem_count == 2
    assert bp.type_counts() == {"Mcq": 2, "TrueFalse": 1, "FreeForm": 1}
    assert bp.difficulty_fractions() == {"Easy": 0.5, "Medium": 0.5, "Hard": 0}
    assert bp.emphasis == ["proofs"] and proposed.problem_count == 3      # the input is not mutated


def test_apply_request_lets_answers_override_and_drops_unknown_units():
    request = REQUEST.model_copy(update={"units": ["Indexing"]})
    answered = Blueprint(units=["SQL Joins & Aggregation"], mcq_count=3, true_false_count=0, free_form_count=0)
    bp = apply_request(answered, request, UNITS, answers_given=True)
    assert bp.units == ["SQL Joins & Aggregation"]
    assert bp.type_counts() == {"Mcq": 3, "TrueFalse": 0, "FreeForm": 0}
    assert bp.problem_count == 2 and bp.easy_fraction == 0.5             # left open: filled from the request
    assert apply_request(Blueprint(), request, UNITS).units == []         # unknown request unit dropped


def test_feedback_plan_rules():
    fp = FeedbackPlan(action="revise", target_problem_keys=["p2"],
                      change_requests=[{"problem_key": "p1", "instruction": "Harder"},
                                       {"problem_key": "p2", "instruction": "Use an MCQ"}])
    assert fp.targets() == ["p2", "p1"]
    with pytest.raises(ValidationError, match="unknown problem key"):
        FeedbackPlan.model_validate(fp.model_dump(), context={"problem_keys": ["p1"]})
    with pytest.raises(ValidationError, match="needs target problems"):
        FeedbackPlan(action="revise")
    assert FeedbackPlan(action="revise", global_instruction="Shorter stems").targets() == []
    with pytest.raises(ValidationError, match="clarifying question"):
        FeedbackPlan(action="clarify")


# --------------------------------------------------------------------------------------------------
# Exam Planner
# --------------------------------------------------------------------------------------------------


def plan_context(**changes):
    blueprint = apply_request(Blueprint(), REQUEST, UNITS)
    return {"request": REQUEST, "blueprint": blueprint, "course_units": UNITS, **changes}


def test_normalized_plan_passes_with_context():
    fixed = normalize_plan(plan(), REQUEST, UNITS)
    assert fixed.keys() == ["p1", "p2"] and fixed.problems[0].unit == "Normalization"
    assert [s.marks for s in fixed.slots()] == [2.5, 2.5, 2.5, 2.5]
    ExamPlan.model_validate(fixed.model_dump(), context=plan_context())


def test_plan_rules_with_context():
    bad = normalize_plan(plan(), REQUEST, UNITS)
    bad.problems[1].question_slots[1].question_type = "Mcq"                     # 3 Mcq, 0 FreeForm
    bad.problems[0].unit = "SQL Joins & Aggregation"                            # not requested
    bad.problems = bad.problems + [bad.problems[0]]                             # 3 problems
    with pytest.raises(ValidationError) as caught:
        ExamPlan.model_validate(bad.model_dump(), context=plan_context())
    text = str(caught.value)
    assert "match the requested mix exactly" in text and "Mcq=4" in text
    assert "wanted 2 problems, got 3" in text and "outside the requested units" in text


def test_plan_difficulty_is_within_one_question():
    ok = normalize_plan(plan(), REQUEST, UNITS)
    ok.problems[0].question_slots[0].difficulty = "Medium"                      # 1 Easy, 3 Medium: off by 1
    ExamPlan.model_validate(ok.model_dump(), context=plan_context())
    ok.problems[0].question_slots[1].difficulty = "Hard"                        # 0 Easy: off by 2
    with pytest.raises(ValidationError, match="Easy questions: wanted about 2 of 4, got 0"):
        ExamPlan.model_validate(ok.model_dump(), context=plan_context())


def test_plan_without_context_only_checks_shape():
    ExamPlan.model_validate(plan().model_dump())
    with pytest.raises(ValidationError):
        ExamPlan(exam_title="x", problems=[])


def test_normalize_plan_uses_the_request_title_and_warns_on_time():
    request = REQUEST.model_copy(update={"exam_title": "Quiz 3: Design", "duration_minutes": 10})
    fixed = normalize_plan(plan(), request, UNITS)
    assert fixed.exam_title == "Quiz 3: Design"
    assert plan_warnings(fixed, request) == [
        "The plan's estimated time (12 min) exceeds the exam duration (10 min)."]


@pytest.mark.parametrize("weights,total,expected", [
    ([1, 1, 1], 10, [3.34, 3.33, 3.33]),
    ([2.5, 2.5, 5], 10, [2.5, 2.5, 5.0]),
    ([1, 2], 7.5, [2.5, 5.0]),
    ([0, 0], 1, [0.5, 0.5]),
    ([3, 1], 0.01, [0.01, 0.0]),
    ([], 10, []),
])
def test_distribute_marks_sums_exactly(weights, total, expected):
    parts = distribute_marks(weights, total)
    assert parts == expected
    assert not weights or round(sum(parts) * 100) == round(total * 100)


# --------------------------------------------------------------------------------------------------
# Question Author
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("build,match", [
    (lambda: mcq(texts=("A", "B")), "3-6 options"),
    (lambda: mcq(texts=("A", "a ", "B")), "distinct"),
    (lambda: mcq(correct=()), "needs a correct option"),
    (lambda: mcq(question_type="TrueFalse"), "exactly the options True and False"),
    (lambda: free_form(correct_answer=""), "model answer"),
    (lambda: free_form(answer_format=" "), "marking rubric"),
    (lambda: free_form(options=[{"text": "x", "is_correct": True}]), "no options"),
    (lambda: mcq(question_text="Which **dependency** holds?"), "question_text must be plain text"),
    (lambda: free_form(correct_answer="$x^2$"), "correct_answer must be plain text"),
    (lambda: mcq(question_text="Using [[chart:c1]], which dependency holds?"), "Template placeholder"),
])
def test_drafted_question_rules(build, match):
    with pytest.raises(ValidationError, match=match):
        build()


def test_drafted_question_context_rules():
    ctx = {"allow_multiple_correct": False, "allow_all_none_of_above": False, "reuse_allowed": False,
           "known_citations": {"lec-05#0012"}, "known_bank_ids": {"b-0102"}}

    def check(question: DraftedQuestion, **changes):
        DraftedQuestion.model_validate(question.model_dump(), context={**ctx, **changes})

    check(mcq())
    with pytest.raises(ValidationError, match="exactly one correct option, got 2"):
        check(mcq(correct=(0, 1)))
    check(mcq(correct=(0, 1)), allow_multiple_correct=True)
    with pytest.raises(ValidationError, match="all/none of the above"):
        check(mcq(texts=("A", "B", "None of the above")))
    with pytest.raises(ValidationError, match="cite at least one"):
        check(mcq(citation_chunk_ids=["lec-99#0001"]))
    with pytest.raises(ValidationError, match="only allowed when bank reuse"):
        check(mcq(source_question_id="b-0102", citation_chunk_ids=[]))
    check(mcq(source_question_id="b-0102", citation_chunk_ids=[]), reuse_allowed=True)
    with pytest.raises(ValidationError, match="not a bank question"):
        check(mcq(source_question_id="q-1042", citation_chunk_ids=[]), reuse_allowed=True)
    tf = mcq(question_type="TrueFalse", texts=("false", "True"), correct=(1,))
    check(tf)


def test_problem_draft_needs_one_question_per_slot():
    slots = [slot("Mcq"), slot("FreeForm")]
    good = ProblemDraft(key="x", questions=[free_form(1), mcq(0)])
    fixed = normalize_problem(good, "p2", [slot("Mcq", marks=4), slot("FreeForm", marks=6)])
    assert fixed.key == "p2" and [q.slot_index for q in fixed.questions] == [0, 1]
    assert [q.marks for q in fixed.questions] == [4, 6]
    ProblemDraft.model_validate(fixed.model_dump(), context={"slots": slots})
    with pytest.raises(ValidationError, match="slot_index values must be 0..1"):
        ProblemDraft.model_validate(ProblemDraft(key="p2", questions=[mcq(0)]).model_dump(),
                                    context={"slots": slots})
    swapped = ProblemDraft(key="p2", questions=[free_form(0), mcq(1)])
    with pytest.raises(ValidationError, match="slot 0 is Mcq, not FreeForm"):
        ProblemDraft.model_validate(swapped.model_dump(), context={"slots": slots})
    ProblemDraft.model_validate(swapped.model_dump(), context={"slots": slots, "allow_type_changes": True})
    with pytest.raises(ValidationError, match="problem_intro must be plain text"):
        ProblemDraft(key="p1", problem_intro="<b>R(A, B)</b>", questions=[mcq()])


def test_problem_warnings_are_soft():
    draft = ProblemDraft(key="p1", questions=[free_form(0, marks=4), mcq(1), mcq(2), mcq(3)])
    found = problem_warnings(draft)
    assert any("rubric awards 2.5 marks but the question is worth 4" in w for w in found)
    assert any("every multiple-choice answer is option 1" in w for w in found)
    assert problem_warnings(ProblemDraft(key="p1", questions=[free_form(0)])) == []


# --------------------------------------------------------------------------------------------------
# Quality Reviewer
# --------------------------------------------------------------------------------------------------


def issue(severity="Error", category="Novelty"):
    return ReviewIssue(question_key="p1q1", severity=severity, category=category, message="Too close to q-1042.")


def test_review_must_cover_exactly_the_targets():
    report = ReviewReport(approved=True, overall_score=90, problems=[ProblemReview(problem_key="p1", verdict="pass")])
    ReviewReport.model_validate(report.model_dump(), context={"targets": ["p1"]})
    with pytest.raises(ValidationError, match=r"missing \['p2'\]"):
        ReviewReport.model_validate(report.model_dump(), context={"targets": ["p1", "p2"]})
    with pytest.raises(ValidationError, match=r"remove \['p1'\]"):
        ReviewReport.model_validate(report.model_dump(), context={"targets": ["p2"]})


def test_normalize_review_makes_verdicts_consistent():
    report = ReviewReport(approved=True, overall_score=80, problems=[
        ProblemReview(problem_key="p1", verdict="pass", issues=[issue()]),
        ProblemReview(problem_key="p2", verdict="pass", issues=[issue("Warning", "Ambiguity")]),
    ])
    fixed = normalize_review(report)
    assert fixed.flagged() == ["p1"] and fixed.approved is False
    assert report.problems[0].verdict == "pass"                          # the input is not mutated


def test_merge_review_keeps_verdicts_of_problems_not_re_reviewed():
    first = ReviewReport(approved=False, overall_score=60, problems=[
        ProblemReview(problem_key="p1", verdict="revise", issues=[issue()]),
        ProblemReview(problem_key="p2", verdict="pass"),
    ])
    second = ReviewReport(approved=True, overall_score=85, problems=[ProblemReview(problem_key="p1", verdict="pass")])
    merged = merge_review(first, second, ["p1", "p2"])
    assert [p.verdict for p in merged.problems] == ["pass", "pass"] and merged.approved
    assert merged.overall_score == 85
    assert merge_review(None, second, ["p1", "p2"]).problems == second.problems
