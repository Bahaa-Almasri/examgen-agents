"""Run evaluation requests, measure generation responses, and aggregate metrics."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import mean
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from examgen.contract import (
    Difficulty, DraftQuestion, Generation, GenerationRequest, GenerationStatus, NoveltyVerdict, QuestionType, to_cents,
)

if TYPE_CHECKING:
    from examgen.runtime.runner import GenerationRunner

@dataclass
class RunRecord:
    """One evaluation run: the request and the response JSON exactly as a client would receive it."""

    name: str
    request: GenerationRequest
    response: dict[str, Any] | None     # Generation JSON (camelCase); None when no response was produced
    seconds: float


@dataclass
class RunMetrics:
    """Metrics of one run. Draft metrics are None when there is no valid Completed draft (or nothing to
    compare with, e.g. ``type_counts_exact`` without a ``questionMix``)."""

    name: str
    status: str                         # the response's status; "NoResponse" / "Invalid" (see run_metrics)
    contract_valid: bool                # the response validates as contract.Generation (no request context)
    question_count: int | None
    type_counts_exact: bool | None      # actual MCQ/TF/FreeForm counts == the request's questionMix
    difficulty_within_one: bool | None  # per level, |actual count - fraction x question count| <= 1
    marks_exact: bool | None            # gradeWeights sum to the request's totalMarks (contract.to_cents)
    grounding_rate: float | None        # proportion of questions with at least one citation
    novelty_mean: float | None          # mean of novelty.maxSimilarity over questions that have one
    novelty_max: float | None
    novelty_ok_rate: float | None       # questions with verdict Ok / questions with a novelty
    first_pass_approved: bool | None    # report.approved and report.revisionRounds == 0
    revision_rounds: int | None
    mcq_keys_ok: bool | None            # every MCQ: distinct options, exactly one correct (unless the request
                                        # allows several, then at least one); None without MCQs
    llm_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    seconds: float


@dataclass
class EvalSummary:
    """Averages over runs. A rate counts only the runs where its metric is not None (None if there are none)."""

    runs: int
    completed: int
    contract_valid_rate: float
    type_counts_exact_rate: float | None
    difficulty_within_one_rate: float | None
    marks_exact_rate: float | None
    grounding_rate: float | None        # mean of the runs' grounding rates
    novelty_mean: float | None          # mean of the runs' novelty means
    novelty_max: float | None           # max over runs
    novelty_ok_rate: float | None
    first_pass_approval_rate: float | None
    mean_revision_rounds: float | None
    mcq_keys_ok_rate: float | None
    mean_llm_calls: float
    mean_tokens: float                  # input + output
    mean_seconds: float


def run_requests(runner: GenerationRunner, requests: Sequence[tuple[str, GenerationRequest]], *,
                 clock: Callable[[], float] = time.monotonic) -> list[RunRecord]:
    """Run each named request with ``runner.run_sync`` and record its JSON response and duration.

    ``response`` is ``Generation.to_json_dict()``; ``seconds`` is ``clock()`` after the run minus ``clock()``
    before it (two calls per request). A run that raises still yields a record (``response`` None), and the
    remaining requests still run.
    """
    records = []
    for name, request in requests:
        start = clock()
        try:
            response = runner.run_sync(request).to_json_dict()
        except Exception:
            response = None
        records.append(RunRecord(name, request, response, clock() - start))
    return records


def _mcq_key_ok(question: DraftQuestion, allow_multiple_correct: bool) -> bool:
    texts = {" ".join(option.option_text.casefold().split()) for option in question.options}
    correct = sum(option.is_correct for option in question.options)
    return len(texts) == len(question.options) and (correct >= 1 if allow_multiple_correct else correct == 1)


def run_metrics(record: RunRecord) -> RunMetrics:
    """Measure one run from its request and response JSON.

    Never raises for a bad response. Without a response, ``status`` is "NoResponse"; a response that does not
    validate keeps its ``status`` string ("Invalid" if it has none). In both cases ``contract_valid`` is
    False, every draft metric is None and the usage counts are 0. A valid response that is not Completed
    has usage counts but no draft metrics.
    """
    metrics = RunMetrics(
        name=record.name, status="NoResponse", contract_valid=False,
        question_count=None, type_counts_exact=None, difficulty_within_one=None, marks_exact=None,
        grounding_rate=None, novelty_mean=None, novelty_max=None, novelty_ok_rate=None,
        first_pass_approved=None, revision_rounds=None, mcq_keys_ok=None,
        llm_calls=0, tool_calls=0, input_tokens=0, output_tokens=0, seconds=record.seconds,
    )
    if record.response is None:
        return metrics
    try:
        generation = Generation.model_validate(record.response)
    except ValidationError:
        status = record.response.get("status") if isinstance(record.response, dict) else None
        metrics.status = status if isinstance(status, str) else "Invalid"
        return metrics

    metrics.status = generation.status.value
    metrics.contract_valid = True
    metrics.llm_calls = generation.usage.llm_calls
    metrics.tool_calls = generation.usage.tool_calls
    metrics.input_tokens = generation.usage.input_tokens
    metrics.output_tokens = generation.usage.output_tokens
    draft, report = generation.draft, generation.report
    if generation.status != GenerationStatus.Completed or draft is None or report is None:
        return metrics

    request = record.request
    questions = [question for problem in draft.problems for question in problem.questions]
    count = len(questions)
    metrics.question_count = count
    if mix := request.question_mix:
        types = Counter(question.question_type for question in questions)
        metrics.type_counts_exact = (
            types[QuestionType.Mcq] == mix.mcq
            and types[QuestionType.TrueFalse] == mix.true_false
            and types[QuestionType.FreeForm] == mix.free_form
        )
    if difficulty := request.difficulty_mix:
        levels = Counter(question.difficulty for question in questions)
        metrics.difficulty_within_one = all(
            abs(levels[level] - fraction * count) <= 1 + 1e-9
            for level, fraction in (
                (Difficulty.Easy, difficulty.easy), (Difficulty.Medium, difficulty.medium),
                (Difficulty.Hard, difficulty.hard),
            )
        )
    earned_cents = sum(to_cents(question.grade_weight) for question in questions)
    metrics.marks_exact = earned_cents == to_cents(request.total_marks)
    metrics.grounding_rate = sum(bool(question.citations) for question in questions) / count
    novelties = [question.novelty for question in questions if question.novelty is not None]
    if novelties:
        similarities = [novelty.max_similarity for novelty in novelties]
        metrics.novelty_mean = mean(similarities)
        metrics.novelty_max = max(similarities)
        metrics.novelty_ok_rate = sum(novelty.verdict == NoveltyVerdict.Ok for novelty in novelties) / len(novelties)
    metrics.revision_rounds = report.revision_rounds
    metrics.first_pass_approved = report.approved and report.revision_rounds == 0
    mcqs = [question for question in questions if question.question_type == QuestionType.Mcq]
    if mcqs:
        metrics.mcq_keys_ok = all(_mcq_key_ok(question, request.allow_multiple_correct) for question in mcqs)
    return metrics


def _mean_measured(values: Sequence[bool | int | float | None]) -> float | None:
    measured = [value for value in values if value is not None]
    return mean(measured) if measured else None


def summarize(metrics: Sequence[RunMetrics]) -> EvalSummary:
    """Aggregate run metrics. Needs at least one run (``ValueError`` otherwise)."""
    if not metrics:
        raise ValueError("At least one generation run is required.")
    return EvalSummary(
        runs=len(metrics),
        completed=sum(run.status == GenerationStatus.Completed for run in metrics),
        contract_valid_rate=mean(run.contract_valid for run in metrics),
        type_counts_exact_rate=_mean_measured([run.type_counts_exact for run in metrics]),
        difficulty_within_one_rate=_mean_measured([run.difficulty_within_one for run in metrics]),
        marks_exact_rate=_mean_measured([run.marks_exact for run in metrics]),
        grounding_rate=_mean_measured([run.grounding_rate for run in metrics]),
        novelty_mean=_mean_measured([run.novelty_mean for run in metrics]),
        novelty_max=max((run.novelty_max for run in metrics if run.novelty_max is not None), default=None),
        novelty_ok_rate=_mean_measured([run.novelty_ok_rate for run in metrics]),
        first_pass_approval_rate=_mean_measured([run.first_pass_approved for run in metrics]),
        mean_revision_rounds=_mean_measured([run.revision_rounds for run in metrics]),
        mcq_keys_ok_rate=_mean_measured([run.mcq_keys_ok for run in metrics]),
        mean_llm_calls=mean(run.llm_calls for run in metrics),
        mean_tokens=mean(run.input_tokens + run.output_tokens for run in metrics),
        mean_seconds=mean(run.seconds for run in metrics),
    )
