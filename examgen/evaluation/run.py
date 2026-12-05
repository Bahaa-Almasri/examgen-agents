"""Run the generation, retrieval and novelty evaluations and write their report."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from examgen.config import PROJECT_ROOT
from examgen.contract import GenerationRequest
from examgen.evaluation.generation import run_metrics, run_requests, summarize
from examgen.evaluation.novelty import calibrate
from examgen.evaluation.report import ReportContext, render_report
from examgen.evaluation.retrieval import retrieval_quality

if TYPE_CHECKING:
    from examgen.evaluation.novelty import NoveltyPair
    from examgen.evaluation.retrieval import GoldQuery
    from examgen.ports import KnowledgeBase
    from examgen.runtime.runner import GenerationRunner

EVAL_REQUESTS_DIR = PROJECT_ROOT / "examples" / "eval"
REPORT_PATH = PROJECT_ROOT / "docs" / "evaluation.md"


def load_eval_requests(folder: Path = EVAL_REQUESTS_DIR) -> list[tuple[str, GenerationRequest]]:
    """The ``*.json`` generation requests of ``folder``, sorted by file name, named by file stem."""
    return [
        (path.stem, GenerationRequest.model_validate_json(path.read_text(encoding="utf-8-sig")))
        for path in sorted(folder.glob("*.json")) if path.is_file()
    ]


def evaluate(*, runner: GenerationRunner, kb: KnowledgeBase, context: ReportContext,
             requests: Sequence[tuple[str, GenerationRequest]], gold: Sequence[GoldQuery],
             pairs: Sequence[NoveltyPair], out_path: Path) -> str:
    """Evaluate the selected course and install the completed report at ``out_path``."""
    runs = [run_metrics(record) for record in run_requests(runner, requests)]
    summary = summarize(runs) if runs else None
    retrieval = retrieval_quality(kb, context.course_id, gold) if gold else None
    calibration = calibrate(pairs, kb.embed_texts) if pairs else None
    text = render_report(context, runs, summary, retrieval, calibration)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=out_path.parent, delete=False)
    temporary_path = Path(file.name)
    try:
        with file:
            file.write(text)
        temporary_path.replace(out_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return text
