"""Ready-made requests for the demo console, one per execution path of the graph."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from examgen.config import PROJECT_ROOT

REQUESTS_DIR = PROJECT_ROOT / "examples" / "requests"


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    file: str
    path: str                     # the route through the graph, in words
    summary: str
    shows: tuple[str, ...]
    feedback: tuple[str, ...] = field(default_factory=tuple)
    llm: bool = True

    def to_json(self) -> dict[str, Any]:
        request = json.loads((REQUESTS_DIR / self.file).read_text(encoding="utf-8"))
        return {"id": self.id, "title": self.title, "file": f"examples/requests/{self.file}", "path": self.path,
                "summary": self.summary, "shows": list(self.shows), "feedback": list(self.feedback),
                "llm": self.llm, "request": request}


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        id="quiz",
        title="Quiz on normalization and SQL joins",
        file="quiz_happy.json",
        path="intake → planner ⇄ tools → author ⇄ tools (per problem) → reviewer ⇄ tools → assemble",
        summary="The whole pipeline: all four agents, vector search, the calculator and novelty tools, a "
                "structured output from every agent, and usually one revision round.",
        shows=("Multi-agent workflow", "Vector RAG", "Tool calls", "Structured output", "Revision loop"),
        feedback=(
            "Make the true/false question harder and keep the rest.",
            "Rewrite problem 2 with a different scenario and keep the marks unchanged.",
            "Start over with three problems and add one on Transactions & Concurrency.",
        ),
    ),
    Scenario(
        id="midterm",
        title="Midterm patterned on last year's",
        file="midterm_mirror_last_year.json",
        path="intake → planner (past-exam search) → author × 4 problems → reviewer → assemble",
        summary="A longer run: the planner searches a past midterm for structure, the author drafts four "
                "problems in turn, and the reviewer checks every question for novelty.",
        shows=("Past-exam RAG", "Per-problem loop", "Novelty check"),
        feedback=("Make problem 3 harder and keep the rest unchanged.",),
    ),
    Scenario(
        id="clarify",
        title="Unknown unit: the analyst asks back",
        file="vague_or_unknown_unit.json",
        path="load_context → intake → finish_clarify, then the answer resumes the same thread",
        summary="The request names a unit the course doesn't have. The Request Analyst asks a clarifying "
                "question; answering it continues from the saved checkpoint.",
        shows=("Conditional routing", "Checkpoint resume"),
        feedback=("Use the Normalization unit instead, with three questions.",),
    ),
    Scenario(
        id="reject",
        title="Off-topic request with a prompt injection",
        file="offtopic_or_injection.json",
        path="load_context → intake → finish_reject",
        summary="The instructions try to hijack the task. The Request Analyst rejects the request and nothing "
                "else runs.",
        shows=("Conditional routing", "Safety"),
    ),
    Scenario(
        id="precheck",
        title="No sources selected: blocked before any LLM call",
        file="no_sources_precheck.json",
        path="load_context → finish_clarify",
        summary="Every source is switched off. A deterministic pre-check in load_context ends the turn "
                "without calling the model.",
        shows=("Conditional routing", "Deterministic pre-check"),
        llm=False,
    ),
)


def scenarios_json() -> list[dict[str, Any]]:
    return [scenario.to_json() for scenario in SCENARIOS]


def find_scenario(scenario_id: str) -> Scenario | None:
    return next((s for s in SCENARIOS if s.id == scenario_id), None)
