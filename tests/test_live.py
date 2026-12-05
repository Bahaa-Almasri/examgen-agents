"""Live end-to-end check against the real LLM (``pytest -m live``).

Every agent runs on the model named by ``LLM_MODEL``; the tools are the scripted ``FakeToolbox`` over the seeded
DB101 course, so this checks the agents and the graph, not retrieval. One run makes roughly 15-30 LLM calls and
is paced by ``LLM_MAX_RPM``, so it takes a few minutes. The generations are written to ``.tmp/live/`` for reading.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from examgen.config import PROJECT_ROOT, Settings
from examgen.contract import Generation, GenerationStatus
from examgen.runtime.runner import GenerationRunner
from tests.fakes import FakeToolbox, seeded_kb
from tests.test_graph import REQUEST

pytestmark = pytest.mark.live

OUT = PROJECT_ROOT / ".tmp" / "live"
TYPE_KEYS = {"Mcq": "mcq", "TrueFalse": "trueFalse", "FreeForm": "freeForm"}


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = Settings()
    if not settings.google_api_key or not settings.google_api_key.get_secret_value():
        pytest.skip("GOOGLE_API_KEY is not set in .env")
    return settings


@pytest.fixture(scope="module")
def runner(settings: Settings):
    runner = GenerationRunner(settings, seeded_kb(), tool_factory=FakeToolbox().factory)
    yield runner
    runner.shutdown()


def save(name: str, generation: Generation) -> dict:
    body = generation.to_json_dict()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8")
    return body


def check_draft(generation: Generation, name: str) -> dict:
    body = save(name, generation)
    assert generation.status == GenerationStatus.Completed, body.get("error") or body.get("clarification")
    assert Generation.model_validate(body) == generation                     # survives the wire round trip
    draft = body["draft"]
    questions = [q for p in draft["problems"] for q in p["questions"]]
    assert len(draft["problems"]) == REQUEST.problem_count
    counts = Counter(TYPE_KEYS[q["questionType"]] for q in questions)
    assert counts == {k: v for k, v in REQUEST.question_mix.model_dump(by_alias=True).items() if v}
    assert sum(q["gradeWeight"] for q in questions) == pytest.approx(REQUEST.total_marks)
    assert {q["unit"] for q in questions} <= set(REQUEST.units)
    for q in questions:
        assert q["questionText"].strip() and q["rationale"].strip()
        if q["questionType"] != "FreeForm":
            assert sum(o["isCorrect"] for o in q["options"]) == 1, q["key"]
    assert body["usage"]["llmCalls"] > 0 and body["usage"]["toolCalls"] > 0
    return body


def test_generate_then_revise_on_feedback(runner: GenerationRunner):
    first = runner.run_sync(REQUEST)
    body = check_draft(first, "turn1")
    assert first.turn == 1 and first.draft_version == 1

    second = runner.feedback_sync(first.generation_id, "Make the true/false question harder and keep the rest.")
    body2 = check_draft(second, "turn2")
    assert second.turn == 2 and second.draft_version == 2
    assert body2["draft"] != body["draft"]
