"""Contract tests: every fixture validates, every draft rule has a failing case, serialization is exact."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from examgen.__main__ import main
from examgen.config import PROJECT_ROOT
from examgen.contract import (
    CONTRACT_MODELS,
    CourseUpsertRequest,
    DocumentUploadForm,
    ExamDraft,
    FeedbackRequest,
    Generation,
    GenerationRequest,
    QuestionSetUpsertRequest,
    SourceQuestion,
    draft_rule_warnings,
    find_markup,
    is_valid_external_id,
    is_valid_generation_id,
    json_schemas,
    model_for_example,
    new_generation_id,
    render_schema,
)

EXAMPLES = PROJECT_ROOT / "contract" / "examples"
SCHEMAS = PROJECT_ROOT / "contract" / "schema"
EXAMPLE_FILES = sorted(EXAMPLES.glob("*.json"))


def load(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


COMPLETED = load("generation.completed.json")
QUIZ = GenerationRequest.model_validate(load("generation-request.quiz.json"))


def draft() -> dict[str, Any]:
    return copy.deepcopy(COMPLETED["draft"])


def question(d: dict[str, Any], key: str) -> dict[str, Any]:
    return next(q for p in d["problems"] for q in p["questions"] if q["key"] == key)


def request(**changes: Any) -> GenerationRequest:
    """The quiz request with some fields changed (snake_case names), re-validated."""
    return GenerationRequest.model_validate({**QUIZ.model_dump(by_alias=False), **changes})


def tf(key: str, weight: float = 1) -> dict[str, Any]:
    """A minimal valid TrueFalse question."""
    return {
        "key": key, "questionText": f"Statement {key}.", "questionType": "TrueFalse", "unit": "SQL Basics",
        "difficulty": "Easy", "bloomLevel": "Remember", "gradeWeight": weight, "estimatedMinutes": 1,
        "correctAnswer": "", "answerFormat": None,
        "options": [{"optionText": "True", "isCorrect": True, "orderIndex": 0},
                    {"optionText": "False", "isCorrect": False, "orderIndex": 1}],
        "citations": [{"sourceKind": "Lecture", "sourceId": "lec-03", "title": "Lecture 3",
                       "location": "p. 1", "chunkId": "lec-03#0001"}],
    }


def grid_draft(problems: int, per_problem: int) -> dict[str, Any]:
    """A draft of TrueFalse questions worth 1 mark each."""
    d = draft()
    d["problems"] = [
        {"key": f"p{n}", "problemNumber": n, "problemLabel": f"Problem {n}", "problemIntro": "",
         "estimatedMinutes": per_problem,
         "questions": [tf(f"p{n}q{m}") for m in range(1, per_problem + 1)]}
        for n in range(1, problems + 1)
    ]
    d["totalMarks"] = problems * per_problem
    return d


def is_valid(d: dict[str, Any], **context: Any) -> bool:
    try:
        ExamDraft.model_validate(d, context=context or None)
        return True
    except ValidationError:
        return False


# ------------------------------------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------------------------------------


def test_examples_exist():
    assert len(EXAMPLE_FILES) >= 15


@pytest.mark.parametrize("path", EXAMPLE_FILES, ids=lambda p: p.name)
def test_every_example_validates(path: Path):
    model = model_for_example(path)
    model.model_validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize(
    "path",
    [p for p in EXAMPLE_FILES if CONTRACT_MODELS[p.name.split(".", 1)[0]][1] == "serialization"],
    ids=lambda p: p.name,
)
def test_response_examples_round_trip_exactly(path: Path):
    """Parsing then serializing a response fixture gives back the same JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out = model_for_example(path).model_validate(data).to_json_dict()
    assert json.loads(json.dumps(out)) == data


def test_unknown_fixture_prefix_is_rejected():
    with pytest.raises(KeyError):
        model_for_example(Path("nonsense.json"))


def test_completed_example_meets_request_dependent_rules():
    known = {c["chunkId"] for p in COMPLETED["draft"]["problems"] for q in p["questions"] for c in q["citations"]}
    Generation.model_validate(COMPLETED, context={"request": QUIZ, "known_chunk_ids": known})


# ------------------------------------------------------------------------------------------------
# Serialization
# ------------------------------------------------------------------------------------------------


def test_whole_marks_serialize_as_integers_and_decimals_stay_decimal():
    text = json.dumps(Generation.model_validate(COMPLETED).to_json_dict())
    assert '"gradeWeight": 2,' in text and '"totalMarks": 10,' in text
    assert '"gradeWeight": 2.0' not in text
    d = draft()
    d["totalMarks"] = 10.5
    question(d, "p1q2")["gradeWeight"] = 6.5
    out = ExamDraft.model_validate(d).to_json_dict()
    assert out["totalMarks"] == 10.5 and out["problems"][0]["questions"][1]["gradeWeight"] == 6.5


def test_wire_names_are_camel_case_and_enums_pascal_case():
    out = Generation.model_validate(COMPLETED).to_json_dict()
    q = out["draft"]["problems"][0]["questions"][0]
    assert {"questionText", "questionType", "gradeWeight", "freeFormOptions", "sourceQuestionId"} <= q.keys()
    assert q["questionType"] == "Mcq" and q["bloomLevel"] == "Apply"
    assert out["status"] == "Completed" and out["contractVersion"] == "1.0"


def test_timestamps_are_utc_with_z_suffix():
    data = copy.deepcopy(COMPLETED)
    data["createdAt"] = "2026-12-04T12:00:00+02:00"
    assert Generation.model_validate(data).to_json_dict()["createdAt"] == "2026-12-04T10:00:00Z"


def test_snake_case_names_are_accepted_too():
    assert FeedbackRequest.model_validate({"message": "x"}).message == "x"
    assert GenerationRequest.model_validate(
        {"course_id": "db101", "exam_type": "Quiz", "duration_minutes": 10, "total_marks": 5}).total_marks == 5


# ------------------------------------------------------------------------------------------------
# Draft rules: each must fail
# ------------------------------------------------------------------------------------------------


def _set(key: str, field: str, value: Any) -> Callable[[dict], None]:
    return lambda d: question(d, key).__setitem__(field, value)


def _mcq_options(*texts_correct: tuple[str, bool]) -> Callable[[dict], None]:
    options = [{"optionText": t, "isCorrect": c, "orderIndex": i} for i, (t, c) in enumerate(texts_correct)]
    return _set("p1q1", "options", options)


BREAKS: dict[str, Callable[[dict], None]] = {
    # TrueFalse
    "tf options reversed": lambda d: question(d, "p2q1")["options"].reverse(),
    "tf lowercase text": _set("p2q1", "options", [{"optionText": "true", "isCorrect": True, "orderIndex": 0},
                                                  {"optionText": "false", "isCorrect": False, "orderIndex": 1}]),
    "tf both correct": _set("p2q1", "options", [{"optionText": "True", "isCorrect": True, "orderIndex": 0},
                                                {"optionText": "False", "isCorrect": True, "orderIndex": 1}]),
    "tf none correct": _set("p2q1", "options", [{"optionText": "True", "isCorrect": False, "orderIndex": 0},
                                                {"optionText": "False", "isCorrect": False, "orderIndex": 1}]),
    "tf third option": lambda d: question(d, "p2q1")["options"].append(
        {"optionText": "Maybe", "isCorrect": False, "orderIndex": 2}),
    "tf correctAnswer set": _set("p2q1", "correctAnswer", "True"),
    "tf answerFormat set": _set("p2q1", "answerFormat", "1 pt"),
    # Mcq
    "mcq 2 options": _mcq_options(("1NF", True), ("2NF", False)),
    "mcq 7 options": _mcq_options(("1NF", True), ("2NF", False), ("3NF", False), ("BCNF", False),
                                  ("4NF", False), ("5NF", False), ("DKNF", False)),
    "mcq duplicate texts": _mcq_options(("1NF", True), ("2NF", False), (" 1nf ", False)),
    "mcq none correct": _mcq_options(("1NF", False), ("2NF", False), ("3NF", False)),
    "mcq empty option text": _mcq_options(("1NF", True), ("", False), ("3NF", False)),
    "mcq option too long": _mcq_options(("1NF", True), ("x" * 1001, False), ("3NF", False)),
    "mcq orderIndex out of order": lambda d: question(d, "p1q1")["options"][0].__setitem__("orderIndex", 9),
    "mcq correctAnswer set": _set("p1q1", "correctAnswer", "1NF"),
    "mcq answerFormat set": _set("p1q1", "answerFormat", "1 pt"),
    "mcq freeFormOptions set": _set("p1q1", "freeFormOptions", {"answerSpaceLines": 5}),
    # FreeForm
    "freeform no model answer": _set("p1q2", "correctAnswer", ""),
    "freeform blank model answer": _set("p1q2", "correctAnswer", "   "),
    "freeform no rubric": _set("p1q2", "answerFormat", None),
    "freeform has options": _set("p1q2", "options", [{"optionText": "a", "isCorrect": True, "orderIndex": 0}]),
    "freeform 2 answer lines": _set("p1q2", "freeFormOptions", {"answerSpaceLines": 2}),
    "freeform 41 answer lines": _set("p1q2", "freeFormOptions", {"answerSpaceLines": 41}),
    # Text limits
    "questionText empty": _set("p1q1", "questionText", ""),
    "questionText too long": _set("p1q1", "questionText", "x" * 4001),
    "unit empty": _set("p1q1", "unit", ""),
    "unit too long": _set("p1q1", "unit", "x" * 101),
    "correctAnswer too long": _set("p1q2", "correctAnswer", "x" * 2001),
    "answerFormat too long": _set("p1q2", "answerFormat", "x" * 4001),
    "rationale too long": _set("p1q1", "rationale", "x" * 2001),
    "examTitle empty": lambda d: d.__setitem__("examTitle", ""),
    "examTitle too long": lambda d: d.__setitem__("examTitle", "x" * 201),
    "studentInstructions too long": lambda d: d.__setitem__("studentInstructions", "x" * 4001),
    "problemLabel empty": lambda d: d["problems"][0].__setitem__("problemLabel", ""),
    "problemLabel too long": lambda d: d["problems"][0].__setitem__("problemLabel", "x" * 201),
    "problemIntro too long": lambda d: d["problems"][0].__setitem__("problemIntro", "x" * 8001),
    # Numbers
    "durationMinutes 601": lambda d: d.__setitem__("durationMinutes", 601),
    "question minutes 601": _set("p1q1", "estimatedMinutes", 601),
    "question minutes negative": _set("p1q1", "estimatedMinutes", -1),
    "question minutes fractional": _set("p1q1", "estimatedMinutes", 1.5),
    "problem minutes 601": lambda d: d["problems"][0].__setitem__("estimatedMinutes", 601),
    "gradeWeight above 100": _set("p1q1", "gradeWeight", 100.01),
    "gradeWeight negative": _set("p1q1", "gradeWeight", -1),
    "gradeWeight 3 decimals": _set("p1q1", "gradeWeight", 1.234),
    "marks do not sum to total": _set("p1q1", "gradeWeight", 3),
    "totalMarks 0": lambda d: d.__setitem__("totalMarks", 0),
    # Structure and keys
    "no problems": lambda d: d.__setitem__("problems", []),
    "problem without questions": lambda d: d["problems"][1].__setitem__("questions", []),
    "problem key wrong": lambda d: d["problems"][0].__setitem__("key", "p9"),
    "problemNumber out of order": lambda d: d["problems"][0].__setitem__("problemNumber", 2),
    "question key wrong": _set("p1q2", "key", "p1q3"),
    # Citations, novelty, reuse
    "no citations": _set("p1q1", "citations", []),
    "chunkId without #": lambda d: question(d, "p1q1")["citations"][0].__setitem__("chunkId", "lec-05"),
    "bad sourceKind": lambda d: question(d, "p1q1")["citations"][0].__setitem__("sourceKind", "Slides"),
    "novelty above 1": lambda d: question(d, "p1q1")["novelty"].__setitem__("maxSimilarity", 1.2),
    "novelty half-filled closest": lambda d: question(d, "p1q1")["novelty"].__setitem__("closestSourceId", None),
    "bad enum spelling": _set("p1q1", "questionType", "MCQ"),
    "bad bloom level": _set("p1q1", "bloomLevel", "Apply it"),
}


@pytest.mark.parametrize("name", BREAKS)
def test_each_rule_has_a_failing_case(name: str):
    d = draft()
    BREAKS[name](d)
    assert not is_valid(d)


def test_unmodified_draft_is_valid():
    assert is_valid(draft())
    assert is_valid(draft(), request=QUIZ)


def test_too_many_problems_and_questions():
    assert is_valid(grid_draft(problems=10, per_problem=4))         # 40 questions, 10 problems
    assert not is_valid(grid_draft(problems=11, per_problem=1))     # 11 problems
    assert not is_valid(grid_draft(problems=1, per_problem=16))     # 16 questions in one problem
    assert not is_valid(grid_draft(problems=3, per_problem=14))     # 42 questions in total


def test_decimal_marks_must_sum_exactly():
    d = draft()
    for key, weight in [("p1q1", 3.33), ("p1q2", 3.33), ("p2q1", 3.34)]:
        question(d, key)["gradeWeight"] = weight
    assert is_valid(d)
    question(d, "p2q1")["gradeWeight"] = 3.35
    assert not is_valid(d)


def test_free_form_answer_space_is_optional_and_bounded():
    for lines, ok in [(None, True), (3, True), (40, True)]:
        d = draft()
        question(d, "p1q2")["freeFormOptions"] = None if lines is None else {"answerSpaceLines": lines}
        assert is_valid(d) is ok


def test_multiple_correct_mcq_depends_on_the_request():
    d = draft()
    question(d, "p1q1")["options"][1]["isCorrect"] = True
    assert not is_valid(d, request=QUIZ)                                     # allowMultipleCorrect false
    assert is_valid(d, request=request(allow_multiple_correct=True))
    assert is_valid(d)                                                       # no request: rule skipped


def test_draft_must_echo_the_request():
    assert not is_valid(draft(), request=request(exam_type="Midterm"))
    assert not is_valid(draft(), request=request(duration_minutes=45))
    assert not is_valid(draft(), request=request(total_marks=20))


def test_citations_must_exist_in_the_index():
    known = {"lec-05#0012", "lec-05#0019", "lec-04#0008"}
    assert is_valid(draft(), known_chunk_ids=known)
    assert not is_valid(draft(), known_chunk_ids=known - {"lec-04#0008"})


def test_bank_reuse_rules():
    bank_text = "An INNER JOIN returns rows from the left table that have no match in the right table."
    d = draft()
    q = question(d, "p2q1")
    q.update(questionText=bank_text, sourceQuestionId="b-0102", citations=[])
    reuse = request(reuse_mode="AllowBankReuse")
    bank = {"b-0102": bank_text}
    assert is_valid(d, request=reuse, bank_questions=bank)                   # verbatim reuse, no citation
    assert not is_valid(d, request=QUIZ, bank_questions=bank)                # NewOnly forbids reuse
    assert not is_valid(d, request=reuse, bank_questions={"b-9999": bank_text})  # not a bank question
    assert not is_valid(d, request=reuse, bank_questions={"b-0102": bank_text + " (edited)"})


def test_novelty_closest_source_may_be_absent():
    d = draft()
    question(d, "p1q1")["novelty"] = {"maxSimilarity": 0, "verdict": "Ok", "closestSourceKind": None,
                                      "closestSourceId": None, "closestSourceTitle": None}
    assert is_valid(d)
    question(d, "p1q1")["novelty"] = None
    assert is_valid(d)


MARKUP = [
    "Use **bold** here.",
    "# Title\nWhat is a key?",
    "See <b>this</b>.",
    'Use <span class="x">this</span>.',
    "Compute \\frac{1}{2}.",
    "Compute $x^2$.",
    "```sql\nSELECT 1;\n```",
    "Use `SELECT` here.",
    "A &amp; B",
    "See [the notes](http://example.org).",
    "| a | b |\n|---|---|\n| 1 | 2 |",
    "Use the chart [[chart:c-17]] to answer.",
    "[[ ref : q 1 ]] Which key?",
]
PLAIN = [
    "SELECT name, COUNT(*)\nFROM t\nWHERE a<b AND c>d\nGROUP BY name;",
    "Compute x^2 + 3x for x = 2.",
    "Is √2 ≤ π? Does A → B hold for {A, D}?",
    "Rows cost $5 per row_id and $6 per page.",
    "Evaluate 2**3 + 4**2.",
    "A  | B\n---+---\n1  | 2",
    "- first item\n- second item",
    "Let M = [[1, 2], [3, 4]]. What is M[0][1]?",
    "Seed the list with [[1]] and [[x]].",
]


@pytest.mark.parametrize("text", MARKUP)
def test_markup_is_rejected(text: str):
    assert find_markup(text)
    d = draft()
    question(d, "p1q1")["questionText"] = text
    assert not is_valid(d)


@pytest.mark.parametrize("text", PLAIN)
def test_plain_text_is_accepted(text: str):
    assert find_markup(text) == []
    d = draft()
    question(d, "p1q2")["correctAnswer"] = text
    assert is_valid(d)


def test_markup_is_rejected_in_options_and_intros():
    d = draft()
    question(d, "p1q1")["options"][0]["optionText"] = "**1NF**"
    assert not is_valid(d)
    d = draft()
    d["problems"][0]["problemIntro"] = "<p>Relation R</p>"
    assert not is_valid(d)


# ------------------------------------------------------------------------------------------------
# Generation envelope
# ------------------------------------------------------------------------------------------------


def _generation(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(COMPLETED)
    data.update(changes)
    return data


@pytest.mark.parametrize("changes", [
    {"draft": None, "report": None},                                        # Completed needs draft+report
    {"report": None},                                                       # draft without report
    {"status": "NeedsClarification", "draft": None, "report": None},        # missing clarification
    {"status": "Rejected", "draft": None, "report": None},                  # missing rejection
    {"status": "Failed", "draft": None, "report": None},                    # missing error
    {"status": "Failed", "error": "boom"},                                  # draft not allowed when Failed
    {"status": "Running", "clarification": {"questions": ["?"]}},           # clarification only when asked
    {"error": "boom"},                                                      # error only when Failed
    {"generationId": "gen_123"},
    {"contractVersion": "2.0"},
    {"turn": -1},
])
def test_generation_envelope_rules(changes: dict[str, Any]):
    with pytest.raises(ValidationError):
        Generation.model_validate(_generation(**changes))


def test_running_revision_keeps_the_previous_draft():
    Generation.model_validate(_generation(status="Running", turn=2,
                                          progress={"currentStep": "interpret_feedback"}))


def test_generation_ids():
    gid = new_generation_id()
    assert is_valid_generation_id(gid) and len(gid) == 36
    assert not is_valid_generation_id("gen_" + "G" * 32)


# ------------------------------------------------------------------------------------------------
# Requests
# ------------------------------------------------------------------------------------------------

BASE_REQUEST = {"courseId": "db101", "examType": "Quiz", "durationMinutes": 30, "totalMarks": 10}


def test_quiz_request_parses():
    assert QUIZ.question_mix and QUIZ.question_mix.total == 3
    assert QUIZ.difficulty_mix and QUIZ.difficulty_mix.medium == 0.5
    assert QUIZ.reuse_mode == "NewOnly" and QUIZ.language == "en"


def test_request_defaults_and_cleanup():
    r = GenerationRequest.model_validate({**BASE_REQUEST, "examTitle": "  ", "units": [" A ", "a", "", "B"],
                                          "unknownField": 1,
                                          "sources": {"documentIds": ["lec-1", "lec-1"]}})
    assert r.exam_title is None
    assert r.units == ["A", "B"]
    assert r.sources.document_ids == ["lec-1"] and r.sources.use_lectures is True
    assert r.reuse_mode == "NewOnly" and r.allow_multiple_correct is False and r.instructions == ""


@pytest.mark.parametrize("changes", [
    {"courseId": "../etc"}, {"courseId": ".."}, {"courseId": ""}, {"courseId": "a b"}, {"courseId": "x" * 65},
    {"examType": "quiz"}, {"examType": None},
    {"durationMinutes": 601}, {"durationMinutes": -1},
    {"totalMarks": 0}, {"totalMarks": 1000.01}, {"totalMarks": 10.005},
    {"problemCount": 0}, {"problemCount": 11},
    {"questionMix": {"mcq": 41}}, {"questionMix": {"mcq": 20, "trueFalse": 20, "freeForm": 1}},
    {"difficultyMix": {"easy": 0.5, "medium": 0.4}}, {"difficultyMix": {"easy": 0.6, "medium": 0.411}},
    {"difficultyMix": {"easy": 1.5}},
    {"instructions": "x" * 2001},
    {"units": [f"u{i}" for i in range(51)]}, {"units": ["x" * 101]},
    {"reuseMode": "allowbankreuse"},
    {"language": "english"},
    {"examTitle": "x" * 201},
])
def test_invalid_requests(changes: dict[str, Any]):
    with pytest.raises(ValidationError):
        GenerationRequest.model_validate({**BASE_REQUEST, **changes})


@pytest.mark.parametrize("changes", [
    {"durationMinutes": 0}, {"totalMarks": 1000}, {"totalMarks": 12.5},
    {"difficultyMix": {"easy": 0.335, "medium": 0.33, "hard": 0.33}},
    {"language": "pt-BR"}, {"problemCount": 10}, {"questionMix": {"mcq": 40}},
])
def test_valid_request_edges(changes: dict[str, Any]):
    GenerationRequest.model_validate({**BASE_REQUEST, **changes})


@pytest.mark.parametrize("message", ["", "   ", "x" * 2001])
def test_invalid_feedback(message: str):
    with pytest.raises(ValidationError):
        FeedbackRequest.model_validate({"message": message})


# ------------------------------------------------------------------------------------------------
# Ingestion shapes
# ------------------------------------------------------------------------------------------------


def test_course_units_are_cleaned_and_limited():
    c = CourseUpsertRequest.model_validate({"courseCode": "DB101", "courseTitle": "DB",
                                            "units": ["SQL Basics", "sql basics", " Normalization "]})
    assert c.units == ["SQL Basics", "Normalization"]
    for bad in [{"units": [f"u{i}" for i in range(51)]}, {"units": ["x" * 101]},
                {"description": "x" * 2001}, {"courseTitle": ""}]:
        with pytest.raises(ValidationError):
            CourseUpsertRequest.model_validate({"courseCode": "DB101", "courseTitle": "DB", **bad})


def test_document_upload_form_limits():
    DocumentUploadForm.model_validate({"externalId": "lec-01", "kind": "Notes", "title": "T", "unit": ""})
    for bad in [{"title": "x" * 201}, {"externalId": ".."}, {"kind": "Slides"}, {"unit": "x" * 101}]:
        with pytest.raises(ValidationError):
            DocumentUploadForm.model_validate({"externalId": "lec-01", "kind": "Lecture", "title": "T", **bad})


def test_question_sets_accept_questions_that_break_draft_rules():
    """Real banks and past exams are looser than drafts: accept and warn, do not reject."""
    loose = {
        "externalId": "q-1", "questionText": "Pick the keys.", "questionType": "Mcq", "unit": "",
        "correctAnswer": "A",
        "options": [{"optionText": "A", "isCorrect": True}, {"optionText": "B", "isCorrect": True}],
    }
    s = QuestionSetUpsertRequest.model_validate({"kind": "Bank", "title": "Bank", "examType": "Final",
                                                 "heldOn": "2025-01-01", "questions": [loose]})
    q = s.questions[0]
    assert q.unit is None and q.difficulty is None
    assert s.exam_type is None and s.held_on is None                     # dropped for banks
    assert draft_rule_warnings(q) == ["MCQ has 2 options", "MCQ has 2 correct options"]


def test_placeholders_make_ingested_questions_figure_questions():
    from examgen.contract import SetQuestion, find_placeholders, strip_placeholders

    marked = {"externalId": "q-7", "questionType": "FreeForm", "correctAnswer": "Two joins.",
              "problemIntro": "Use the schema in [[chart:c-17]].", "questionText": "Write the query."}
    plain = {"externalId": "q-8", "questionType": "FreeForm", "correctAnswer": "x",
             "questionText": "Let M = [[1, 2], [3, 4]]. Transpose it."}
    s = QuestionSetUpsertRequest.model_validate({"kind": "PastExam", "title": "Final", "questions": [marked, plain]})
    q7, q8 = s.questions
    assert q7.has_figures and q7.has_placeholders() and not q8.has_figures
    assert "contains template placeholders; treated as a figure question" in draft_rule_warnings(q7)
    assert draft_rule_warnings(q8) == []
    assert find_placeholders(q7.problem_intro) == ["[[chart:c-17]]"]
    assert strip_placeholders("Use  the schema in [[chart:c-17]] now.\n[[ref:a]]") == "Use the schema in now."
    option = {"externalId": "q-9", "questionType": "Mcq", "questionText": "Pick one.",
              "options": [{"optionText": "[[ref:o1]]", "isCorrect": True}]}
    assert SetQuestion.model_validate(option).has_figures
    # alreadyOnExam questions are flagged the same way
    request = GenerationRequest.model_validate({**QUIZ.to_json_dict(), "alreadyOnExam": [marked]})
    assert request.already_on_exam[0].has_figures


def test_question_set_rules():
    q = {"externalId": "q-1", "questionText": "T?", "questionType": "TrueFalse"}
    with pytest.raises(ValidationError, match="duplicate"):
        QuestionSetUpsertRequest.model_validate({"kind": "Bank", "title": "B", "questions": [q, q]})
    with pytest.raises(ValidationError):
        QuestionSetUpsertRequest.model_validate({"kind": "Bank", "title": "B",
                                                 "questions": [{k: v for k, v in q.items() if k != "externalId"}]})
    too_many = [{**q, "externalId": f"q-{i}"} for i in range(2001)]
    with pytest.raises(ValidationError):
        QuestionSetUpsertRequest.model_validate({"kind": "Bank", "title": "B", "questions": too_many})


def test_already_on_exam_questions_need_no_external_id():
    SourceQuestion.model_validate({"questionText": "T?", "questionType": "FreeForm"})


@pytest.mark.parametrize("value,ok", [
    ("db101", True), ("lec-05", True), ("A.b_c-9", True), ("x" * 64, True),
    ("", False), (".", False), ("..", False), ("a/b", False), ("a b", False), ("x" * 65, False),
    ("lec-05\n", False),
])
def test_external_id_check(value: str, ok: bool):
    assert is_valid_external_id(value) is ok


# ------------------------------------------------------------------------------------------------
# JSON Schema
# ------------------------------------------------------------------------------------------------


def test_committed_schemas_are_up_to_date():
    """contract/schema/ must match the models. Fix with: python -m examgen export-schema"""
    for prefix, schema in json_schemas().items():
        path = SCHEMAS / f"{prefix}.schema.json"
        assert path.exists(), f"missing {path.name}"
        assert path.read_text(encoding="utf-8") == render_schema(schema), f"{path.name} is stale"
    assert {p.name for p in SCHEMAS.glob("*.json")} == {f"{p}.schema.json" for p in CONTRACT_MODELS}


def test_export_schema_command(tmp_path: Path):
    assert main(["export-schema", "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.schema.json"))) == len(CONTRACT_MODELS)


def test_draft_schema_uses_wire_names():
    schema = json_schemas()["exam-draft"]
    q = schema["$defs"]["DraftQuestion"]
    assert "freeFormOptions" in q["properties"] and "free_form_options" not in q["properties"]
    assert "freeFormOptions" in q["required"]                    # responses always carry every field
    assert schema["$defs"]["QuestionType"]["enum"] == ["Mcq", "TrueFalse", "FreeForm"]
