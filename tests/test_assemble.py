"""Draft assembly: numbering, marks, canonical options, plain text, citations, novelty, review issues."""

import pytest

from examgen.config import Settings
from examgen.contract import Generation, GenerationRequest, NoveltyVerdict, SourceKind, find_markup
from examgen.graph.assemble import AssembleError, AssembleInputs, assemble_draft, novelty_text, to_plain_text
from examgen.graph.schemas import (
    Blueprint,
    DraftedOption,
    DraftedQuestion,
    ExamPlan,
    PlannedProblem,
    ProblemDraft,
    ProblemReview,
    QuestionSlot,
    ReviewIssue,
    ReviewReport,
    normalize_plan,
)
from examgen.graph.state import SourceRef
from examgen.tools.base import NoveltyMatch
from tests.fakes import UNITS, seeded_kb

SETTINGS = Settings(_env_file=None)
REQUEST = GenerationRequest.model_validate({
    "courseId": "db101", "examType": "Quiz", "durationMinutes": 30, "totalMarks": 10,
    "questionMix": {"mcq": 1, "trueFalse": 1, "freeForm": 1}})
LEC = SourceRef(chunk_id="lec-05#0012", source_kind=SourceKind.Lecture, source_id="lec-05", title="Lecture 5",
                location="p. 6", unit="Normalization", text="BCNF ...")
LEC_JOINS = SourceRef(chunk_id="lec-04#0008", source_kind=SourceKind.Lecture, source_id="lec-04",
                      title="Lecture 4", location="slide 7", unit="SQL Joins & Aggregation", text="LEFT JOIN ...")
BANK = SourceRef(chunk_id="db101-bank#b-0102", source_kind=SourceKind.Bank, source_id="b-0102", title="DB101 Bank",
                 unit="SQL Joins & Aggregation", set_id="db101-bank")
SOURCES = {s.chunk_id: s for s in (LEC, LEC_JOINS, BANK)}


def slot(qtype, marks=1.0, minutes=4):
    return QuestionSlot(question_type=qtype, difficulty="Easy", bloom_level="Apply", marks=marks,
                        estimated_minutes=minutes, focus="f")


def make_plan(request=REQUEST) -> ExamPlan:
    return normalize_plan(ExamPlan(
        exam_title="**Quiz** 3", student_instructions="<b>Answer</b> all &amp; show work.", problems=[
            PlannedProblem(key="p1", title="BCNF", unit="Normalization", question_slots=[slot("Mcq"), slot("FreeForm")]),
            PlannedProblem(key="p2", title="Joins", unit="SQL Joins & Aggregation", question_slots=[slot("TrueFalse")]),
        ]), request, UNITS)


def q(slot_index, qtype, cites=("lec-05#0012",), **changes) -> DraftedQuestion:
    data = {"slot_index": slot_index, "question_type": qtype, "question_text": f"Question {slot_index} about {qtype}?",
            "unit": "normalization", "difficulty": "Easy", "bloom_level": "Apply", "marks": 1, "estimated_minutes": 4,
            "citation_chunk_ids": list(cites)}
    if qtype == "Mcq":
        data["options"] = [DraftedOption(text=t, is_correct=i == 2) for i, t in enumerate(["1NF", "2NF", "BCNF"])]
    elif qtype == "TrueFalse":
        data["options"] = [DraftedOption(text="false", is_correct=False), DraftedOption(text="TRUE", is_correct=True)]
    else:
        data.update(correct_answer="R1(A, B) and R2(A, C).", answer_format="Full marks for a lossless BCNF split.",
                    answer_space_lines=0)
    data.update(changes)
    return DraftedQuestion.model_validate(data)


def drafts(**overrides) -> dict[str, ProblemDraft]:
    base = {"p1": ProblemDraft(key="p1", problem_intro="Consider R(A, B, C) with A → B.",
                               questions=[q(1, "FreeForm"), q(0, "Mcq")]),
            "p2": ProblemDraft(key="p2", questions=[q(0, "TrueFalse", cites=("lec-04#0008",),
                                                       unit="SQL Joins & Aggregation")])}
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


def passed(*keys) -> ReviewReport:
    return ReviewReport(approved=True, overall_score=88, problems=[ProblemReview(problem_key=k, verdict="pass")
                                                                   for k in keys])


def inputs(**changes) -> AssembleInputs:
    base = dict(request=REQUEST, plan=make_plan(), drafts=drafts(), course_units=UNITS, sources=dict(SOURCES),
                settings=SETTINGS, review=passed("p1", "p2"), revision_round=0)
    base.update(changes)
    return AssembleInputs(**base)


def ok_novelty(items):
    return [NoveltyMatch(key=i.key, max_similarity=0.3, verdict=NoveltyVerdict.Ok, closest_source_kind="Bank",
                         closest_source_id="b-0102", closest_source_title="DB101 Bank") for i in items]


def test_happy_path_builds_a_contract_valid_draft():
    out = assemble_draft(inputs(), check_novelty=ok_novelty)
    draft, report = out.draft, out.report
    assert [p.key for p in draft.problems] == ["p1", "p2"] and draft.problems[1].problem_label == "Problem 2"
    keys = [(qq.key, qq.question_type) for qq in draft.questions()]
    assert keys == [("p1q1", "Mcq"), ("p1q2", "FreeForm"), ("p2q1", "TrueFalse")]
    assert [qq.grade_weight for qq in draft.questions()] == [3.34, 3.33, 3.33]
    assert round(sum(qq.grade_weight for qq in draft.questions()) * 100) == 1000
    mcq, free, tf = draft.questions()
    assert mcq.correct_answer == "" and mcq.answer_format is None and mcq.options[2].is_correct
    assert [(o.option_text, o.is_correct, o.order_index) for o in tf.options] == [("True", True, 0), ("False", False, 1)]
    assert free.free_form_options.answer_space_lines == 6 and free.unit == "Normalization"
    assert free.citations[0].chunk_id == "lec-05#0012" and free.citations[0].source_id == "lec-05"
    assert draft.problems[0].estimated_minutes == 8
    assert draft.exam_title == "Quiz 3" and draft.student_instructions == "Answer all & show work."
    assert mcq.novelty.verdict == "Ok" and mcq.novelty.closest_source_id == "b-0102"
    assert report.approved and report.overall_score == 88 and report.issues == []
    assert report.blueprint_adherence.requested.mcq == 1 and report.blueprint_adherence.requested.easy is None
    assert report.blueprint_adherence.actual.easy == 1.0
    # the pieces fit a Completed generation envelope
    Generation.model_validate({"generationId": "gen_" + "0" * 32, "courseId": "db101", "status": "Completed",
                               "turn": 1, "draftVersion": 1, "draft": draft.to_json_dict(),
                               "report": report.to_json_dict(), "createdAt": "2026-01-01T00:00:00Z",
                               "updatedAt": "2026-01-01T00:00:00Z"})


def test_request_title_wins_and_answer_space_is_clamped():
    request = REQUEST.model_copy(update={"exam_title": "Quiz 3: Design"})
    small = drafts(p1=ProblemDraft(key="p1", questions=[q(0, "Mcq"), q(1, "FreeForm", answer_space_lines=2)]))
    out = assemble_draft(inputs(request=request, plan=make_plan(request), drafts=small))
    assert out.draft.exam_title == "Quiz 3: Design"
    assert out.draft.questions()[1].free_form_options.answer_space_lines == 3


def test_unknown_citations_are_dropped_with_a_warning():
    mixed = drafts(p1=ProblemDraft(key="p1", questions=[q(0, "Mcq", cites=("lec-99#0001", "lec-05#0012")),
                                                        q(1, "FreeForm")]))
    out = assemble_draft(inputs(drafts=mixed))
    assert [c.chunk_id for c in out.draft.questions()[0].citations] == ["lec-05#0012"]
    assert any("dropped citation id(s) not returned by any tool: lec-99#0001" in w for w in out.warnings)


def test_uncited_questions_get_a_fallback_citation_or_fail():
    uncited = drafts(p1=ProblemDraft(key="p1", questions=[q(0, "Mcq", cites=()), q(1, "FreeForm")]))
    out = assemble_draft(inputs(drafts=uncited))
    assert out.draft.questions()[0].citations[0].chunk_id == "lec-05#0012"        # same unit
    issue = out.report.issues[0]
    assert (issue.question_key, issue.category, issue.severity) == ("p1q1", "Grounding", "Warning")

    lonely = drafts(p1=ProblemDraft(key="p1", questions=[q(0, "Mcq", cites=()), q(1, "FreeForm", cites=())]))
    found = SourceRef(chunk_id="lec-06#0001", source_kind=SourceKind.Lecture, source_id="lec-06", title="Lecture 6")
    out = assemble_draft(inputs(drafts=lonely, sources={"lec-04#0008": LEC_JOINS}),
                         find_source=lambda text, unit: found)
    assert out.draft.questions()[0].citations[0].chunk_id == "lec-06#0001"
    assert out.draft.questions()[1].citations[0].chunk_id == "lec-06#0001"         # same problem, no 2nd search
    assert set(out.new_sources) == {"lec-06#0001"}
    with pytest.raises(AssembleError, match="p1q1 could not be grounded"):
        assemble_draft(inputs(drafts=lonely, sources={"lec-04#0008": LEC_JOINS}), find_source=lambda t, u: None)


def test_markup_is_removed_mechanically():
    assert to_plain_text("Compute $x^2$ when \\frac{a}{b} \\leq 3 and `SELECT *`") == \
        "Compute x^2 when (a)/(b) <= 3 and SELECT *"
    assert to_plain_text("# Title\n**bold** [link](http://x.y) &lt;b&gt;hi&lt;/b&gt;") == "Title\nbold link (http://x.y) hi"
    for text in ["\\begin{array} a \\end{array}", "<span class='x'>a</span>", "$$ a $$", "a | b\n--- | ---"]:
        assert find_markup(to_plain_text(text)) == [], text
    assert to_plain_text("A → B, x <= 3, 50% & more") == "A → B, x <= 3, 50% & more"      # plain stays
    assert to_plain_text("Using [[chart:c1]] and **R**, find the key.") == "Using and R, find the key."
    assert to_plain_text("M = [[1, 2], [3, 4]]") == "M = [[1, 2], [3, 4]]"


def test_too_similar_and_duplicates_become_issues_and_block_approval():
    def novelty(items):
        results = ok_novelty(items)
        results[0] = NoveltyMatch(key="p1q1", max_similarity=0.96, verdict="TooSimilar", closest_source_kind="PastExam",
                                  closest_source_id="q-1042", closest_source_title="Midterm")
        results[1] = results[1].model_copy(update={"duplicate_of": "p2q1", "duplicate_similarity": 0.95})
        results[2] = results[2].model_copy(update={"duplicate_of": "p1q2", "duplicate_similarity": 0.95,
                                                   "verdict": "Similar", "max_similarity": 0.85})
        return results

    out = assemble_draft(inputs(), check_novelty=novelty)
    found = [(i.question_key, i.severity, i.category) for i in out.report.issues]
    assert ("p1q1", "Warning", "Novelty") in found and ("p2q1", "Info", "Novelty") in found
    assert sum("nearly duplicates" in i.message for i in out.report.issues) == 1
    assert out.report.approved is False
    assert out.draft.questions()[0].novelty.verdict == "TooSimilar"


def test_a_failed_novelty_check_is_a_warning():
    def broken(items):
        raise RuntimeError("index down")

    out = assemble_draft(inputs(), check_novelty=broken)
    assert out.draft.questions()[0].novelty is None
    assert any("novelty check failed" in w for w in out.warnings)


def test_unresolved_review_errors_are_downgraded_not_dropped():
    review = ReviewReport(approved=False, overall_score=55, problems=[
        ProblemReview(problem_key="p1", verdict="revise", issues=[ReviewIssue(
            question_key="p1q2", severity="Error", category="Accuracy", message="The key is wrong.",
            suggested_fix="Use R2(A, C).")]),
        ProblemReview(problem_key="p2", verdict="pass")])
    out = assemble_draft(inputs(review=review, revision_round=2))
    issue = out.report.issues[0]
    assert issue.severity == "Warning" and issue.question_key == "p1q2" and issue.problem_key == "p1"
    assert issue.message == "Unresolved after 2 revision round(s): The key is wrong. Suggested fix: Use R2(A, C)."
    assert out.report.approved is False and out.report.revision_rounds == 2
    assert len(out.draft.problems) == 2                                             # the problem stays


def test_missing_problems_are_left_out_and_renumbered():
    review = ReviewReport(approved=True, overall_score=70, problems=[ProblemReview(
        problem_key="p2", verdict="pass", issues=[ReviewIssue(question_key="p2q1", severity="Info",
                                                               category="Difficulty", message="Easy.")])])
    out = assemble_draft(inputs(drafts=drafts(p1=None), review=review))
    assert [p.key for p in out.draft.problems] == ["p1"] and out.draft.questions()[0].grade_weight == 10
    assert out.report.issues[0].question_key == "p1q1" and out.report.issues[0].problem_key == "p1"
    assert any("Problem p1 could not be written" in w for w in out.warnings)
    with pytest.raises(AssembleError, match="No problem"):
        assemble_draft(inputs(drafts={}))


def test_without_a_review_the_draft_is_not_approved():
    out = assemble_draft(inputs(review=None))
    assert not out.report.approved and out.report.overall_score == 0
    assert "could not be completed" in out.report.issues[0].message


def test_bank_reuse_is_copied_verbatim_from_the_knowledge_base():
    kb = seeded_kb()
    request = REQUEST.model_copy(update={"reuse_mode": "AllowBankReuse"})
    reused = drafts(p2=ProblemDraft(key="p2", questions=[q(
        0, "TrueFalse", cites=(), source_question_id="b-0102", question_text="INNER JOIN keeps unmatched rows.")]))

    def novelty(items):
        results = ok_novelty(items)
        results[2] = NoveltyMatch(key="p2q1", max_similarity=1.0, verdict="TooSimilar", closest_source_kind="Bank",
                                  closest_source_id="b-0102", closest_source_title="DB101 Bank")
        return results

    out = assemble_draft(inputs(request=request, plan=make_plan(request), drafts=reused), check_novelty=novelty,
                         bank_lookup=lambda ids: kb.get_questions("db101", ids))
    tf = out.draft.questions()[2]
    assert tf.source_question_id == "b-0102" and tf.citations == []
    assert tf.question_text.startswith("An INNER JOIN returns rows from the left table")
    assert [o.is_correct for o in tf.options] == [False, True]                      # the bank's key
    assert out.report.issues == [] and out.report.approved                         # reusing itself is expected

    # without AllowBankReuse the id is dropped and the question needs a citation
    out = assemble_draft(inputs(drafts=reused), bank_lookup=lambda ids: kb.get_questions("db101", ids))
    assert out.draft.questions()[2].source_question_id is None and out.draft.questions()[2].citations


def test_contract_violations_that_code_cannot_fix_fail_clearly():
    two_correct = drafts(p1=ProblemDraft(key="p1", questions=[
        q(0, "Mcq", options=[DraftedOption(text=t, is_correct=True) for t in ("A", "B", "C")]), q(1, "FreeForm")]))
    with pytest.raises(AssembleError, match="exactly one correct option"):
        assemble_draft(inputs(drafts=two_correct))


def test_requested_counts_come_from_the_effective_blueprint():
    blueprint = Blueprint(mcq_count=1, true_false_count=1, free_form_count=1, easy_fraction=0.5,
                          medium_fraction=0.5, hard_fraction=0)
    out = assemble_draft(inputs(blueprint=blueprint))
    assert out.report.blueprint_adherence.requested.easy == 0.5


def test_novelty_text_uses_question_and_options():
    assert novelty_text(q(0, "Mcq")) == "Question 0 about Mcq?\n1NF | 2NF | BCNF"
