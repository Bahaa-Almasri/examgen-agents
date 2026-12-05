"""HTTP API with TestClient: auth, ids, problem+json, ingestion endpoints, and the generation flow."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from examgen.api.app import create_app
from examgen.config import Settings
from examgen.contract import (
    Course,
    CourseSummary,
    Document,
    Generation,
    Health,
    MessageTrace,
    ProblemDetails,
    QuestionSetSummary,
)
from examgen.runtime.runner import GenerationRunner
from tests.fakes import FakeToolbox, ScriptedLLM, seeded_kb
from tests.test_contract import load
from tests.test_graph import REQUEST, happy_script, problem, proceed, review, true_false
from tests.fakes import ai_text

KEY = "test-key"
AUTH = {"X-Service-Key": KEY}


class Service:
    def __init__(self, script=(), kb=None, **settings) -> None:
        self.settings = Settings(_env_file=None, agent_service_key=SecretStr(KEY), **settings)
        self.kb = kb if kb is not None else seeded_kb()
        self.llm = ScriptedLLM(list(script))
        self.runner = GenerationRunner(self.settings, self.kb, llm_factory=lambda role: self.llm,
                                       tool_factory=FakeToolbox().factory, sleep=lambda s: None)
        self.client = TestClient(create_app(self.settings, kb=self.kb, runner=self.runner),
                                 raise_server_exceptions=False)

    def poll(self, gid: str, timeout: float = 10.0) -> dict:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            body = self.client.get(f"/v1/generations/{gid}", headers=AUTH).json()
            if body["status"] != "Running":
                return body
            time.sleep(0.01)
        raise AssertionError("generation did not finish")


def assert_problem(response, status: int) -> ProblemDetails:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    details = ProblemDetails.model_validate(response.json())
    assert details.status == status and details.type == "about:blank"
    return details


@pytest.fixture
def service() -> Service:
    return Service()


class Unfinished:
    """A knowledge base whose every method is still unimplemented."""

    def __getattr__(self, name: str):
        def method(*args, **kwargs):
            raise NotImplementedError(f"{name} is not implemented yet")

        return method


# --------------------------------------------------------------------------------------------------
# Health, auth, ids, errors
# --------------------------------------------------------------------------------------------------


def test_health_needs_no_key_and_matches_the_contract(service):
    response = service.client.get("/health")
    assert response.status_code == 200
    health = Health.model_validate(response.json())
    assert health.course_count == 1 and health.contract_version == "1.0"
    assert health.embeddings_model == "BAAI/bge-small-en-v1.5"


def test_health_answers_when_the_index_is_not_available():
    s = Service(kb=Unfinished())
    health = Health.model_validate(s.client.get("/health").json())
    assert health.index_status == "Empty" and health.course_count == 0


@pytest.mark.parametrize("headers", [{}, {"X-Service-Key": "wrong"}, {"X-Service-Key": ""}])
def test_missing_or_wrong_key_is_401(service, headers):
    assert_problem(service.client.get("/v1/courses/db101", headers=headers), 401)


def test_allow_no_auth_skips_the_key():
    s = Service(allow_no_auth=True)
    assert s.client.get("/v1/courses/db101").status_code == 200


@pytest.mark.parametrize("method,path", [
    ("GET", "/v1/courses/bad%20id"), ("GET", "/v1/courses/..."), ("GET", "/v1/courses/" + "x" * 65),
    ("DELETE", "/v1/courses/db101/documents/bad%21id"), ("GET", "/v1/generations/gen_123"),
    ("GET", "/v1/generations/GEN_" + "a" * 32)])
def test_malformed_ids_are_400(service, method, path):
    details = assert_problem(service.client.request(method, path, headers=AUTH), 400)
    assert "must" in details.detail


def test_unknown_ids_are_404(service):
    assert_problem(service.client.get("/v1/courses/nope", headers=AUTH), 404)
    assert_problem(service.client.get("/v1/generations/gen_" + "0" * 32, headers=AUTH), 404)
    assert_problem(service.client.delete("/v1/courses/db101/documents/nope", headers=AUTH), 404)
    assert_problem(service.client.get("/v1/no-such-route", headers=AUTH), 404)


def test_validation_errors_are_422_with_field_errors(service):
    details = assert_problem(service.client.put("/v1/courses/db102", headers=AUTH, json={"courseTitle": "x"}), 422)
    assert "courseCode" in details.errors
    details = assert_problem(service.client.post("/v1/generations", headers=AUTH, json={
        **REQUEST.to_json_dict(), "difficultyMix": {"easy": 0.9, "medium": 0.9, "hard": 0}}), 422)
    assert any("sum to 1" in m for msgs in details.errors.values() for m in msgs)


def test_malformed_json_is_400(service):
    response = service.client.put("/v1/courses/db102", headers={**AUTH, "content-type": "application/json"},
                                  content=b"{not json")
    assert_problem(response, 400)


def test_unimplemented_parts_answer_501_and_crashes_500():
    s = Service(kb=Unfinished())
    assert_problem(s.client.put("/v1/courses/db101", headers=AUTH, json={"courseCode": "DB", "courseTitle": "T"}),
                   501)

    class Broken:
        def get_course(self, course_id):
            raise RuntimeError("disk path /secret exploded")

    s = Service(kb=Broken())
    details = assert_problem(s.client.get("/v1/courses/db101/documents", headers=AUTH), 500)
    assert "secret" not in json.dumps(details.to_json_dict())


# --------------------------------------------------------------------------------------------------
# Courses, documents, question sets
# --------------------------------------------------------------------------------------------------


def test_course_lifecycle(service):
    body = load("course-upsert-request.db101.json")
    response = service.client.put("/v1/courses/db102", headers=AUTH, json=body)
    assert response.status_code == 200 and Course.model_validate(response.json()).course_id == "db102"
    summary = CourseSummary.model_validate(service.client.get("/v1/courses/db102", headers=AUTH).json())
    assert summary.document_count == 0
    assert service.client.delete("/v1/courses/db102", headers=AUTH).status_code == 204
    assert_problem(service.client.delete("/v1/courses/db102", headers=AUTH), 404)


def upload(service, filename: str, data: bytes, course="db101", **form):
    fields = {"externalId": "lec-09", "kind": "Lecture", "title": "Lecture 9", **form}
    return service.client.post(f"/v1/courses/{course}/documents", headers=AUTH, data=fields,
                               files={"file": (filename, data, "application/octet-stream")})


def test_document_upload_list_and_delete(service):
    response = upload(service, "lec-09.md", "# Indexes\nB+ trees keep keys sorted.".encode(), unit="Indexing")
    assert response.status_code == 201, response.text
    assert Document.model_validate(response.json()).external_id == "lec-09"
    listed = service.client.get("/v1/courses/db101/documents", headers=AUTH).json()
    assert "lec-09" in [d["externalId"] for d in listed]
    assert service.client.delete("/v1/courses/db101/documents/lec-09", headers=AUTH).status_code == 204


@pytest.mark.parametrize("filename,data,status", [
    ("virus.exe", b"MZ...", 415),
    ("fake.pdf", b"not a pdf", 415),
    ("slides.pptx", b"%PDF-1.7", 415),
    ("notes.txt", b"\xff\xfe\x00b\x00a\x00d", 415),
    ("real.pdf", b"%PDF-1.7\n...", 201),
])
def test_upload_type_checks(service, filename, data, status):
    response = upload(service, filename, data)
    if status == 201:
        assert response.status_code == 201
    else:
        assert_problem(response, status)


def test_upload_form_is_validated_and_course_must_exist(service):
    assert_problem(upload(service, "a.md", b"x", kind="Poster"), 422)
    assert_problem(upload(service, "a.md", b"x", externalId="bad id"), 422)
    assert_problem(upload(service, "a.md", b"x", course="nope"), 404)


def test_large_uploads_are_413():
    s = Service(max_upload_mb=1)
    assert_problem(upload(s, "big.txt", b"x" * (2 * 1024 * 1024)), 413)
    assert_problem(upload(s, "big.txt", b"x" * (1024 * 1024 + 10)), 413)       # under the header margin


def test_question_set_lifecycle(service):
    body = load("question-set-upsert-request.bank.json")
    response = service.client.put("/v1/courses/db101/question-sets/bank-2", headers=AUTH, json=body)
    assert response.status_code == 200, response.text
    assert QuestionSetSummary.model_validate(response.json()).external_id == "bank-2"
    ids = [s["externalId"] for s in service.client.get("/v1/courses/db101/question-sets", headers=AUTH).json()]
    assert "bank-2" in ids
    assert service.client.delete("/v1/courses/db101/question-sets/bank-2", headers=AUTH).status_code == 204
    assert_problem(service.client.put("/v1/courses/nope/question-sets/s1", headers=AUTH, json=body), 404)


# --------------------------------------------------------------------------------------------------
# Generations
# --------------------------------------------------------------------------------------------------


def test_generate_poll_feedback_poll():
    s = Service(happy_script())
    response = s.client.post("/v1/generations", headers=AUTH, json=REQUEST.to_json_dict())
    assert response.status_code == 202
    started = Generation.model_validate(response.json())
    assert started.status == "Running" and response.headers["location"] == f"/v1/generations/{started.generation_id}"

    done = Generation.model_validate(s.poll(started.generation_id))
    assert done.status == "Completed" and done.draft is not None and done.report.approved

    s.llm.script += [{"action": "revise", "target_problem_keys": ["p2"],
                      "change_requests": [{"problem_key": "p2", "instruction": "Clearer."}]},
                     ai_text("Rewriting."), problem("p2", true_false()), ai_text("Checked."), review(("p2", "pass"))]
    response = s.client.post(f"/v1/generations/{started.generation_id}/feedback", headers=AUTH,
                             json=load("feedback-request.revision.json"))
    assert response.status_code == 202 and response.json()["turn"] == 2
    again = Generation.model_validate(s.poll(started.generation_id))
    assert again.status == "Completed" and again.turn == 2 and again.draft_version == 2

    trace = MessageTrace.model_validate(
        s.client.get(f"/v1/generations/{started.generation_id}/messages", headers=AUTH).json())
    assert trace.turn == 2 and {a.agent for a in trace.agents} == {"RequestAnalyst", "ExamPlanner",
                                                                   "QuestionAuthor", "QualityReviewer"}


def test_feedback_is_409_unless_completed_or_needs_clarification():
    s = Service([{"decision": "reject", "rejection_reason": "Off topic."}])
    gid = s.client.post("/v1/generations", headers=AUTH, json=REQUEST.to_json_dict()).json()["generationId"]
    assert s.poll(gid)["status"] == "Rejected"
    assert_problem(s.client.post(f"/v1/generations/{gid}/feedback", headers=AUTH, json={"message": "please"}), 409)
    assert_problem(s.client.post(f"/v1/generations/{gid}/feedback", headers=AUTH, json={"message": ""}), 422)


def test_generation_for_an_unknown_course_is_404(service):
    body = {**REQUEST.to_json_dict(), "courseId": "nope"}
    assert_problem(service.client.post("/v1/generations", headers=AUTH, json=body), 404)


def test_too_many_generations_is_429_with_retry_after():
    gate = threading.Event()

    def blocked(messages):
        gate.wait(10)
        return proceed()

    s = Service([blocked], max_concurrent_generations=1)
    try:
        assert s.client.post("/v1/generations", headers=AUTH, json=REQUEST.to_json_dict()).status_code == 202
        response = s.client.post("/v1/generations", headers=AUTH, json=REQUEST.to_json_dict())
        assert_problem(response, 429)
        assert int(response.headers["retry-after"]) > 0
    finally:
        gate.set()
        s.runner.shutdown()
