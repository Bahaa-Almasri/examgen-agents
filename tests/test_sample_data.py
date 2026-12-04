"""The synthetic DB101 sample course (plan section 15): shape, coverage and the rendered PDF and PPTX."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from examgen.config import PROJECT_ROOT
from examgen.contract import (
    ALLOWED_DOCUMENT_SUFFIXES,
    CourseUpsertRequest,
    Difficulty,
    DocumentUploadForm,
    QuestionSetKind,
    QuestionSetUpsertRequest,
    QuestionType,
    draft_rule_warnings,
    find_markup,
    is_valid_external_id,
)

SAMPLE = PROJECT_ROOT / "sample_data" / "db101"
EXAMPLES = PROJECT_ROOT / "contract" / "examples"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9][\w'-]*", text))


@pytest.fixture(scope="module")
def course() -> CourseUpsertRequest:
    return CourseUpsertRequest.model_validate(_json(SAMPLE / "course.json"))


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    return _json(SAMPLE / "manifest.json")


@pytest.fixture(scope="module")
def question_sets(manifest: dict[str, Any]) -> dict[str, QuestionSetUpsertRequest]:
    return {entry["externalId"]: QuestionSetUpsertRequest.model_validate(_json(SAMPLE / entry["file"]))
            for entry in manifest["questionSets"]}


@pytest.fixture(scope="module")
def maker() -> Any:
    spec = importlib.util.spec_from_file_location("make_sample_files", PROJECT_ROOT / "scripts" / "make_sample_files.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while the class is built
    spec.loader.exec_module(module)
    return module


def pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    return "\n".join(page.extract_text() for page in PdfReader(path, strict=True).pages)


def pptx_text(path: Path) -> str:
    from pptx import Presentation

    return "\n".join(shape.text_frame.text for slide in Presentation(path).slides for shape in slide.shapes
                     if shape.has_text_frame)


def document_text(path: Path) -> str:
    if path.suffix == ".pdf":
        return pdf_text(path)
    if path.suffix == ".pptx":
        return pptx_text(path)
    return path.read_text(encoding="utf-8")


# ---- course and manifest ---------------------------------------------------------------------------


def test_course_matches_the_contract_example(course: CourseUpsertRequest) -> None:
    assert course.course_code == "DB101"
    assert course.course_title == "Introduction to Database Systems"
    assert course.units == [
        "ER Modeling", "Relational Model & Keys", "SQL Basics", "SQL Joins & Aggregation", "Normalization",
        "Transactions & Concurrency",
    ]
    assert course == CourseUpsertRequest.model_validate(_json(EXAMPLES / "course-upsert-request.db101.json"))


def test_manifest_documents_are_valid_upload_forms(manifest: dict[str, Any], course: CourseUpsertRequest) -> None:
    documents = manifest["documents"]
    assert len(documents) == 6
    ids = [d["externalId"] for d in documents]
    assert ids == [f"lec-0{n}" for n in range(1, 7)]
    for entry in documents:
        form = DocumentUploadForm.model_validate({k: v for k, v in entry.items() if k != "file"})
        path = SAMPLE / entry["file"]
        assert path.is_file(), entry["file"]
        assert path.suffix in ALLOWED_DOCUMENT_SUFFIXES
        assert path.parent.name == "lectures"
        assert form.unit in course.units
    # each unit has exactly one lecture, and the PDF and PPTX loaders are both exercised
    assert sorted(d["unit"] for d in documents) == sorted(course.units)
    assert {Path(d["file"]).suffix for d in documents} == {".md", ".pdf", ".pptx"}


def test_lectures_folder_holds_exactly_the_manifest_files(manifest: dict[str, Any]) -> None:
    listed = {Path(d["file"]).name for d in manifest["documents"]}
    assert {p.name for p in (SAMPLE / "lectures").iterdir()} == listed


def test_manifest_question_sets(manifest: dict[str, Any], question_sets: dict[str, QuestionSetUpsertRequest]) -> None:
    ids = [entry["externalId"] for entry in manifest["questionSets"]]
    assert ids == ["db101-bank", "midterm-fall-2025", "final-fall-2025"]
    assert all(is_valid_external_id(i) for i in ids)
    assert question_sets["db101-bank"].kind is QuestionSetKind.Bank
    assert question_sets["midterm-fall-2025"].kind is QuestionSetKind.PastExam
    assert question_sets["final-fall-2025"].kind is QuestionSetKind.PastExam


# ---- question sets ---------------------------------------------------------------------------------


def test_every_question_is_labelled_plain_and_follows_the_draft_rules(
        question_sets: dict[str, QuestionSetUpsertRequest], course: CourseUpsertRequest) -> None:
    seen: set[str] = set()
    for set_id, question_set in question_sets.items():
        for q in question_set.questions:
            assert q.external_id not in seen, f"{q.external_id} is used twice across sets"
            seen.add(q.external_id)
            assert q.unit in course.units, (set_id, q.external_id)
            assert q.difficulty is not None, (set_id, q.external_id)
            assert draft_rule_warnings(q) == [], (set_id, q.external_id)
            for text in q.texts():
                assert find_markup(text) == [], (set_id, q.external_id, text)
            if q.question_type is QuestionType.Mcq:
                assert len(q.options) == 4
                assert len({o.option_text for o in q.options}) == 4
            if q.question_type is QuestionType.FreeForm:
                assert q.correct_answer and q.answer_format and not q.options


def test_bank_covers_every_unit_type_and_difficulty(question_sets: dict[str, QuestionSetUpsertRequest],
                                                    course: CourseUpsertRequest) -> None:
    bank = question_sets["db101-bank"]
    assert 40 <= len(bank.questions) <= 50
    assert all(q.grade_weight is None and not q.has_figures and q.problem_number is None for q in bank.questions)
    types = Counter((q.unit, q.question_type) for q in bank.questions)
    levels = Counter((q.unit, q.difficulty) for q in bank.questions)
    for unit in course.units:
        assert all(types[(unit, t)] >= 2 for t in QuestionType), unit
        assert all(levels[(unit, d)] >= 2 for d in Difficulty), unit


@pytest.mark.parametrize(("set_id", "exam_type", "total", "problems"), [
    ("midterm-fall-2025", "Midterm", Decimal(50), 4),
    ("final-fall-2025", "Final", Decimal(100), 5),
])
def test_past_exams_have_grouping_and_marks(question_sets: dict[str, QuestionSetUpsertRequest], set_id: str,
                                            exam_type: str, total: Decimal, problems: int) -> None:
    exam = question_sets[set_id]
    assert exam.exam_type == exam_type and exam.held_on is not None
    assert 12 <= len(exam.questions) <= 15
    assert all(q.grade_weight is not None and q.grade_weight > 0 for q in exam.questions)
    assert sum(Decimal(str(q.grade_weight)) for q in exam.questions) == total
    numbers = [q.problem_number for q in exam.questions]
    assert numbers == sorted(numbers) and set(numbers) == set(range(1, problems + 1))
    for number in set(numbers):
        group = [q for q in exam.questions if q.problem_number == number]
        assert {q.problem_label for q in group} == {f"Problem {number}"}
        assert len({q.problem_intro for q in group}) == 1, f"problem {number} repeats different intros"
    assert {q.question_type for q in exam.questions} == set(QuestionType)


def test_past_exams_cover_the_units_they_claim(question_sets: dict[str, QuestionSetUpsertRequest],
                                               course: CourseUpsertRequest) -> None:
    midterm_units = {q.unit for q in question_sets["midterm-fall-2025"].questions}
    assert midterm_units == set(course.units[:4])
    assert {q.unit for q in question_sets["final-fall-2025"].questions} == set(course.units)
    figures = [q.external_id for q in question_sets["final-fall-2025"].questions if q.has_figures]
    assert figures == ["f25-03"]


def test_past_exam_questions_are_not_copied_from_the_bank(question_sets: dict[str, QuestionSetUpsertRequest]) -> None:
    def norm(text: str) -> str:
        return " ".join(re.findall(r"\w+", text.casefold()))

    bank = {norm(q.question_text) for q in question_sets["db101-bank"].questions}
    for set_id in ("midterm-fall-2025", "final-fall-2025"):
        assert not bank & {norm(q.question_text) for q in question_sets[set_id].questions}


# ---- lectures ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted((SAMPLE / "lectures").glob("*.md")) + sorted((SAMPLE / "sources").glob("*.md")),
                         ids=lambda p: p.name)
def test_markdown_lectures_are_full_length(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Lecture ")
    assert 1200 <= _words(text) <= 2000, _words(text)


def test_every_lecture_source_is_rendered(manifest: dict[str, Any], maker: Any) -> None:
    sources = {p.name for p in (SAMPLE / "sources").glob("*.md")}
    assert sources == {source for source, _ in maker.TARGETS}
    listed = {Path(d["file"]).name for d in manifest["documents"]}
    assert {target for _, target in maker.TARGETS} <= listed


@pytest.mark.parametrize(("name", "phrases"), [
    ("lec-06.pdf", ["Lecture 6", "precedence graph", "Two-phase locking (2PL)", "wound-wait", "READ COMMITTED",
                    "write-ahead logging"]),
    ("lec-02.pptx", ["Lecture 2", "candidate key", "Referential integrity", "ON DELETE CASCADE",
                     "Relational algebra", "natural join"]),
])
def test_rendered_lectures_open_and_carry_their_text(name: str, phrases: list[str]) -> None:
    path = SAMPLE / "lectures" / name
    assert path.read_bytes().startswith(b"%PDF-" if name.endswith(".pdf") else b"PK\x03\x04")
    text = document_text(path)
    for phrase in phrases:
        assert phrase in text, phrase
    assert 1200 <= _words(text) <= 2200


def test_committed_renders_are_up_to_date(tmp_path: Path, maker: Any) -> None:
    """Rebuild from sources/; the committed files must carry the same text (run the script if this fails)."""
    for path in maker.build(tmp_path):
        committed = SAMPLE / "lectures" / path.name
        assert document_text(path) == document_text(committed), (
            f"{path.name} is stale: run python scripts/make_sample_files.py")


def test_render_is_deterministic(tmp_path: Path, maker: Any) -> None:
    first = {p.name: p.read_bytes() for p in maker.build(tmp_path / "a")}
    second = {p.name: p.read_bytes() for p in maker.build(tmp_path / "b")}
    assert first == second


def test_pdf_metadata_and_pptx_title(maker: Any) -> None:
    from pptx import Presentation
    from pypdf import PdfReader

    meta = PdfReader(SAMPLE / "lectures" / "lec-06.pdf").metadata
    assert meta.title == "Lecture 6 — Transactions and Concurrency Control"
    deck = Presentation(SAMPLE / "lectures" / "lec-02.pptx")
    assert deck.slides[0].shapes.title.text == "Lecture 2 — The Relational Model and Keys"
    assert len(deck.slides) > 8


def test_markdown_parser_handles_the_subset(maker: Any) -> None:
    blocks = maker.parse_markdown(
        "# Title\n\nSome **bold** `code`\ntext.\n\n- item one\n  continues\n2. second\n\n```\nSELECT 1;\n```\n\n"
        "| A | B |\n|---|---|\n| x | y |\n")
    assert [(b.kind, b.text) for b in blocks if b.kind not in ("code", "table")] == [
        ("h1", "Title"), ("p", "Some bold code text."), ("li", "item one continues"), ("li", "second")]
    assert blocks[2].marker == "-" and blocks[3].marker == "2."
    assert blocks[4].lines == ["SELECT 1;"]
    assert blocks[5].rows == [["A", "B"], ["x", "y"]]


def test_pdf_strings_are_escaped_and_mapped(maker: Any) -> None:
    assert maker._pdf_string("a (b) \\ c") == "(a \\(b\\) \\\\ c)"
    assert maker._pdf_string("T1 → T2") == "(T1 -> T2)"
    assert maker._pdf_string("—") == "(\\227)"  # em dash in WinAnsiEncoding


# ---- retrieval gold set ------------------------------------------------------------------------------


def test_retrieval_gold_set(manifest: dict[str, Any]) -> None:
    gold = _json(SAMPLE / "retrieval_gold.json")
    assert gold["courseId"] == "db101"
    queries = gold["queries"]
    assert len(queries) == 12
    assert len({q["id"] for q in queries}) == 12
    assert len({q["query"].casefold() for q in queries}) == 12
    documents = {d["externalId"] for d in manifest["documents"]}
    expected = Counter(q["expectedDocumentId"] for q in queries)
    assert set(expected) == documents and set(expected.values()) == {2}


def test_gold_queries_paraphrase_rather_than_quote(manifest: dict[str, Any]) -> None:
    """No query may share a run of 6 words with its lecture, so hits come from meaning, not copied text."""
    def grams(text: str) -> set[tuple[str, ...]]:
        words = re.findall(r"\w+", text.casefold())
        return {tuple(words[i:i + 6]) for i in range(len(words) - 5)}

    files = {d["externalId"]: SAMPLE / d["file"] for d in manifest["documents"]}
    for query in _json(SAMPLE / "retrieval_gold.json")["queries"]:
        lecture = grams(document_text(files[query["expectedDocumentId"]]))
        assert not grams(query["query"]) & lecture, query["id"]


# ---- synthetic data note -----------------------------------------------------------------------------


def test_sample_readme_states_the_data_is_synthetic() -> None:
    note = "All sample content is synthetic and written for this project. No real course or student data."
    assert note in (PROJECT_ROOT / "sample_data" / "README.md").read_text(encoding="utf-8")
