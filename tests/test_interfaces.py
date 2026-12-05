"""The interfaces between the agent system and the knowledge base / tools."""

import json

import pytest

from examgen.config import Settings
from examgen.contract import (
    CourseUpsertRequest,
    DocumentUploadForm,
    NoveltyVerdict,
    QuestionSetUpsertRequest,
    SetQuestion,
)
from examgen.ingest.service import ChromaKnowledgeBase
from examgen.ports import CourseNotFound, KnowledgeBase, question_embedding_text, source_question_text
from examgen.tools.base import (
    ALL_TOOL_NAMES,
    LectureHit,
    QuestionHit,
    ToolContext,
    novelty_verdict,
    to_tool_json,
    truncate,
)
from tests.fakes import UNITS, FakeKnowledgeBase, FakeToolbox, HashEmbeddings, cosine, seeded_kb


def test_knowledge_base_implementations_match_the_protocol(tmp_path):
    assert isinstance(FakeKnowledgeBase(), KnowledgeBase)
    assert isinstance(ChromaKnowledgeBase(Settings(_env_file=None, data_dir=tmp_path)), KnowledgeBase)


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


# ---- shared search interface ---------------------------------------------------------------------


def test_question_embedding_text_is_question_and_options_without_placeholders():
    assert question_embedding_text("Which key?", ["A", " B ", ""]) == "Which key?\nA | B"
    assert question_embedding_text("  True or false?  ") == "True or false?"
    assert question_embedding_text("See [[image:er-1.png]] below. Which entity is weak?") == (
        "See below. Which entity is weak?")
    q = SetQuestion.model_validate({"externalId": "x", "questionType": "Mcq", "problemIntro": "Shared intro.",
                                    "questionText": "Pick one.", "correctAnswer": "secret",
                                    "options": [{"optionText": "1NF"}, {"optionText": "2NF"}]})
    assert source_question_text(q) == "Pick one.\n1NF | 2NF"          # no intro, no answer
    intro_only = SetQuestion(external_id="y", question_type="FreeForm", problem_intro="Only an intro.")
    assert source_question_text(intro_only) == "Only an intro."


def test_draft_novelty_text_is_built_like_the_index_text():
    from examgen.graph.assemble import novelty_text
    from examgen.graph.schemas import DraftedOption, DraftedQuestion

    drafted = DraftedQuestion(slot_index=0, question_type="Mcq", question_text="Which?", unit="u",
                              difficulty="Easy", bloom_level="Remember", marks=1, estimated_minutes=1,
                              options=[DraftedOption(text=t, is_correct=t == "B") for t in "ABC"])
    assert novelty_text(drafted) == question_embedding_text("Which?", ["A", "B", "C"])


def test_hash_embeddings_are_deterministic_and_word_based():
    emb = HashEmbeddings()
    a, b, c = emb.embed_documents(["lossless join decomposition", "decomposition join lossless", "wound wait"])
    assert a == b and cosine(a, b) == pytest.approx(1.0)
    assert cosine(a, c) < 0.2
    assert emb.embed_query("lossless join decomposition") == a


def sample_kb() -> FakeKnowledgeBase:
    kb = seeded_kb()
    kb.upsert_course("other", CourseUpsertRequest(course_code="X1", course_title="Other", units=UNITS))
    kb.add_document("db101", DocumentUploadForm(external_id="lec-06", kind="Lecture", title="Lecture 6",
                                                unit="Transactions & Concurrency"),
                    "lec-06.md", ("Wait-die and wound-wait prevent deadlocks. " * 40).encode())
    kb.add_document("other", DocumentUploadForm(external_id="lec-06", kind="Lecture", title="Other 6"),
                    "lec-06.md", b"Wait-die and wound-wait prevent deadlocks in the other course.")
    kb.put_question_set("db101", "final", QuestionSetUpsertRequest.model_validate({
        "kind": "PastExam", "title": "Final", "examType": "Final", "questions": [
            {"externalId": "f-1", "questionType": "TrueFalse", "unit": "Transactions & Concurrency",
             "difficulty": "Easy", "questionText": "Wound-wait aborts the younger transaction.",
             "options": [{"optionText": "True", "isCorrect": True}, {"optionText": "False"}]},
            {"externalId": "f-2", "questionType": "FreeForm", "hasFigures": True,
             "questionText": "Explain wound-wait using Figure 2.", "correctAnswer": "..."},
        ]}))
    return kb


def test_fake_search_chunks_ranks_filters_and_stays_in_the_course():
    kb = sample_kb()
    hits = kb.search_chunks("db101", "wound-wait deadlocks", k=2)
    assert [h.document_id for h in hits] == ["lec-06", "lec-06"] and hits[0].chunk_id.startswith("lec-06#000")
    assert 0 < hits[1].similarity <= hits[0].similarity <= 1 and hits[0].title == "Lecture 6"
    assert all(len(h.text) <= 1000 for h in kb.search_chunks("db101", "x", k=8))
    assert kb.search_chunks("db101", "wound-wait", unit="Normalization")
    assert {h.unit for h in kb.search_chunks("db101", "wound-wait", unit="Normalization", k=8)} == {"Normalization"}
    assert kb.search_chunks("db101", "wound-wait", document_ids=[]) == []
    assert {h.document_id for h in kb.search_chunks("db101", "x", k=8, document_ids=["lec-04"])} == {"lec-04"}
    assert {h.title for h in kb.search_chunks("other", "wound-wait", k=8)} == {"Other 6"}
    assert kb.search_chunks("nope", "wound-wait") == []
    kb.delete_document("db101", "lec-06")
    assert "lec-06" not in {h.document_id for h in kb.search_chunks("db101", "wound-wait", k=8)}


def test_fake_search_questions_filters_and_never_returns_figure_questions():
    kb = sample_kb()
    best = kb.search_questions("db101", "Wound-wait aborts the younger transaction.")[0]
    assert best.stored.question.external_id == "f-1" and best.stored.set_kind == "PastExam"
    assert best.similarity == pytest.approx(cosine(kb.embed_texts(["Wound-wait aborts the younger transaction."])[0],
                                                   kb.embed_texts(["Wound-wait aborts the younger transaction.\n"
                                                                   "True | False"])[0]))
    ids = {m.stored.question.external_id for m in kb.search_questions("db101", "Figure 2 wound-wait", k=8)}
    assert "f-2" not in ids
    assert {m.stored.set_kind for m in kb.search_questions("db101", "join", k=8, kinds=["Bank"])} == {"Bank"}
    assert kb.search_questions("db101", "join", kinds=[]) == []
    assert {m.stored.set_id for m in kb.search_questions("db101", "x", k=8, set_ids=["final"])} == {"final"}
    assert [m.stored.question.external_id for m in kb.search_questions(
        "db101", "x", k=8, question_type="TrueFalse", difficulty="Easy", unit="Transactions & Concurrency")] == ["f-1"]
    assert kb.search_questions("other", "Wound-wait aborts the younger transaction.") == []


def test_fake_list_questions_includes_figures_in_set_order():
    kb = sample_kb()
    listed = [(s.set_id, s.question.external_id) for s in kb.list_questions("db101")]
    assert listed == [("db101-bank", "b-0102"), ("final", "f-1"), ("final", "f-2"), ("midterm-fall-2025", "q-1042")]
    assert kb.list_questions("nope") == []
    assert set(kb.get_questions("db101", ["f-2", "zzz"])) == {"f-2"}
