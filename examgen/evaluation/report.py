"""Render the evaluation report as Markdown."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from examgen.evaluation.generation import EvalSummary, RunMetrics
from examgen.evaluation.novelty import Calibration
from examgen.evaluation.retrieval import RetrievalQuality


@dataclass(frozen=True)
class ReportContext:
    """Facts printed at the top of the report."""

    course_id: str
    llm_model: str
    embeddings: str              # llm.embeddings_id(settings), e.g. "fastembed:BAAI/bge-small-en-v1.5"
    generated_on: date
    novelty_similar: float       # the thresholds the runs used
    novelty_too_similar: float


def _cell(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.2f}"
    return " ".join(str(value).splitlines()).replace("\\", "\\\\").replace("|", "\\|")


def _table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    return [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows),
    ]


def _rate(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def render_report(context: ReportContext, runs: Sequence[RunMetrics], summary: EvalSummary | None,
                  retrieval: RetrievalQuality | None, calibration: Calibration | None) -> str:
    """Format evaluation settings and measured results as Markdown tables."""
    lines = [
        "# Evaluation", "",
        *_table(("Setting", "Value"), [
            ("Course", context.course_id), ("LLM model", context.llm_model), ("Embeddings", context.embeddings),
            ("Generated on", context.generated_on), ("Similar threshold", context.novelty_similar),
            ("Too similar threshold", context.novelty_too_similar),
        ]),
        "", "## Generation runs", "",
    ]
    if not runs or summary is None:
        lines.append("Not run.")
    else:
        lines.extend(_table(("Metric", "Value"), [
            ("Runs", summary.runs), ("Completed", summary.completed),
            ("Contract valid", _rate(summary.contract_valid_rate)),
            ("Exact question mix", _rate(summary.type_counts_exact_rate)),
            ("Difficulty within one question", _rate(summary.difficulty_within_one_rate)),
            ("Exact marks", _rate(summary.marks_exact_rate)),
            ("Grounding", _rate(summary.grounding_rate)),
            ("Mean novelty similarity", summary.novelty_mean), ("Maximum novelty similarity", summary.novelty_max),
            ("Novelty verdict OK", _rate(summary.novelty_ok_rate)),
            ("First-pass approval", _rate(summary.first_pass_approval_rate)),
            ("Mean revision rounds", summary.mean_revision_rounds), ("Valid MCQ keys", _rate(summary.mcq_keys_ok_rate)),
            ("Mean LLM calls", summary.mean_llm_calls), ("Mean total tokens", summary.mean_tokens),
            ("Mean seconds", summary.mean_seconds),
        ]))
        lines.append("")
        lines.extend(_table(
            ("Request", "Status", "Contract valid", "Questions", "Exact question mix", "Difficulty within one",
             "Exact marks", "Grounding", "Mean similarity", "Max similarity", "Novelty OK", "First-pass approval",
             "Revision rounds", "MCQ keys valid", "LLM calls", "Tool calls", "Input tokens", "Output tokens",
             "Seconds"),
            [
                (run.name, run.status, run.contract_valid, run.question_count, run.type_counts_exact,
                 run.difficulty_within_one, run.marks_exact, _rate(run.grounding_rate), run.novelty_mean,
                 run.novelty_max,
                 _rate(run.novelty_ok_rate), run.first_pass_approved, run.revision_rounds, run.mcq_keys_ok,
                 run.llm_calls, run.tool_calls, run.input_tokens, run.output_tokens, run.seconds)
                for run in runs
            ],
        ))

    lines.extend(("", "## Retrieval quality", ""))
    if retrieval is None:
        lines.append("Not run.")
    else:
        hit_rates = {"hit@1": _rate(retrieval.hit_at_1), f"hit@{retrieval.k}": _rate(retrieval.hit_at_k)}
        lines.extend(_table(("Metric", "Value"), list(hit_rates.items())))
        lines.append("")
        lines.extend(_table(("ID", "Query", "Expected document", "Rank"), [
            (result.query.id, result.query.query, result.query.expected_document_id, result.rank)
            for result in retrieval.results
        ]))

    lines.extend(("", "## Novelty threshold calibration", ""))
    if calibration is None:
        lines.append("Not run.")
    else:
        lines.extend(_table(("Metric", "Value"), [
            ("Minimum paraphrase similarity", calibration.paraphrase_min),
            ("Maximum unrelated similarity", calibration.unrelated_max),
            ("Separable", calibration.separable),
        ]))
        lines.append("")
        lines.extend(_table(("Threshold", "In use", "Suggested"), [
            ("Similar", context.novelty_similar, calibration.similar),
            ("Too similar", context.novelty_too_similar, calibration.too_similar),
        ]))
        lines.append("")
        lines.extend(_table(("ID", "Label", "Source ID", "Similarity"), [
            (score.pair.id, score.pair.label, score.pair.source_id, score.similarity)
            for score in calibration.scores
        ]))
    return "\n".join(lines) + "\n"
