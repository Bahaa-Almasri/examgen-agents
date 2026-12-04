"""The interfaces between the agent system and the knowledge base / tools."""

import json

import pytest

from examgen.config import Settings
from examgen.contract import CourseUpsertRequest, DocumentUploadForm, NoveltyVerdict
from examgen.ingest.service import ChromaKnowledgeBase
from examgen.ports import CourseNotFound, KnowledgeBase
from examgen.tools.base import (
    ALL_TOOL_NAMES,
    LectureHit,
    QuestionHit,
    ToolContext,
    novelty_verdict,
    to_tool_json,
    truncate,
)
from tests.fakes import FakeKnowledgeBase, FakeToolbox, seeded_kb


def test_knowledge_base_implementations_match_the_protocol():
    assert isinstance(FakeKnowledgeBase(), KnowledgeBase)
    assert isinstance(ChromaKnowledgeBase(Settings(_env_file=None)), KnowledgeBase)


def test_fake_knowledge_base_behaves_like_the_contract_says():
    kb = seeded_kb()
    summary = kb.course_summary("db101")
    assert summary and summary.document_count == 2 and summary.bank_question_count == 1
    assert summary.past_exam_question_count == 1
    with pytest.raises(CourseNotFound):
        kb.add_document("nope", DocumentUploadForm(external_id="x", kind="Lecture", title="T"), "x.md", b"x")
    created = kb.get_course("db101").created_at
    kb.upsert_course("db101", CourseUpsertRequest(course_code="DB101", course_title="Renamed"))
    assert kb.get_course("db101").created_at == created
    assert set(kb.get_questions("db101", ["b-0102", "q-1042", "zzz"])) == {"b-0102", "q-1042"}
    assert kb.get_questions("other", ["b-0102"]) == {}


def test_tool_results_use_camel_case_and_question_hits_have_a_citation_id():
    hit = QuestionHit(question_id="q-1", set_id="mid-25", set_title="Midterm", set_kind="PastExam",
                      question_type="Mcq", question_text="Which?")
    payload = json.loads(to_tool_json([hit]))[0]
    assert payload["citeAs"] == "mid-25#q-1" and payload["questionType"] == "Mcq"
    assert "examType" not in payload                       # None fields are left out


def test_tool_json_drops_list_items_to_fit():
    hits = [LectureHit(chunk_id=f"d#{i:04d}", document_id="d", title="T", text="x" * 500) for i in range(20)]
    text = to_tool_json(hits, max_chars=4000)
    assert len(text) <= 4000
    assert 0 < len(json.loads(text)) < 20


def test_truncate_marks_the_cut():
    assert truncate("abc", 10) == "abc"
    assert truncate("x" * 700, 600) == "x" * 599 + "…"


def test_novelty_verdict_uses_the_thresholds():
    s = Settings(_env_file=None, novelty_similar=0.8, novelty_too_similar=0.9)
    assert novelty_verdict(0.79, s) == NoveltyVerdict.Ok
    assert novelty_verdict(0.8, s) == NoveltyVerdict.Similar
    assert novelty_verdict(0.95, s) == NoveltyVerdict.TooSimilar


def test_fake_toolbox_offers_every_tool():
    ctx = ToolContext(course_id="db101", settings=Settings(_env_file=None), kb=seeded_kb())
    tools = FakeToolbox().factory(ctx)
    assert set(tools) == set(ALL_TOOL_NAMES)
    assert json.loads(tools["calculate"].invoke({"expression": "2 + 3 * 4"}))["result"] == 14
