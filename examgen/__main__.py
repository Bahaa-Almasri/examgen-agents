"""Command-line entry point: python -m examgen <command> [options]."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from examgen import __version__

DEFAULT_SAMPLE_COURSE = "db101"


def _not_ready(command: str, phase: int) -> Callable[[argparse.Namespace], int]:
    """Placeholder for commands that later build phases implement (``main`` reports it and exits 1)."""

    def run(_args: argparse.Namespace) -> int:
        raise NotImplementedError(f"'{command}' is not implemented yet (build phase {phase}).")

    return run


def _export_schema(args: argparse.Namespace) -> int:
    from pathlib import Path

    from examgen.config import PROJECT_ROOT
    from examgen.contract import CONTRACT_VERSION, export_json_schemas

    out_dir = Path(args.out) if args.out else PROJECT_ROOT / "contract" / "schema"
    written = export_json_schemas(out_dir)
    print(f"Wrote {len(written)} JSON Schema files (contract {CONTRACT_VERSION}) to {out_dir}")
    return 0


def _export_graph(args: argparse.Namespace) -> int:
    from pathlib import Path

    from examgen.config import PROJECT_ROOT
    from examgen.graph.build import export_mermaid, structure_graph

    path = export_mermaid(structure_graph(), Path(args.out) if args.out else PROJECT_ROOT / "docs" / "graph.mmd")
    print(f"Wrote the graph diagram to {path}")
    return 0


def _ingest_sample(args: argparse.Namespace) -> int:
    from examgen.ingest.folder import ingest_course_folder, sample_course_dir

    return _run_ingest(args.course, sample_course_dir(args.course))


def _ingest(args: argparse.Namespace) -> int:
    from pathlib import Path

    return _run_ingest(args.course, Path(args.dir))


def _run_ingest(course_id: str, folder) -> int:
    from examgen.config import get_settings
    from examgen.ingest.folder import ingest_course_folder
    from examgen.ingest.service import ChromaKnowledgeBase
    from examgen.ports import KnowledgeBaseError
    try:
        report = ingest_course_folder(ChromaKnowledgeBase(get_settings()), course_id, folder)
    except KnowledgeBaseError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError:
        print("Could not read the course folder.", file=sys.stderr)
        return 1
    for document in report.documents:
        warnings = f"; warnings: {', '.join(document.warnings)}" if document.warnings else ""
        print(f"{document.external_id}: {document.chunk_count} chunks, {document.page_count} pages{warnings}")
    for item in report.question_sets:
        print(f"{item.external_id}: {item.question_count} questions")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import logging

    import uvicorn

    from examgen.api.app import create_app
    from examgen.config import get_settings

    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app(settings)
    # one worker: generations and their checkpoints live in this process's memory
    uvicorn.run(app, host=args.host or settings.host, port=args.port or settings.port, workers=1,
                log_level=settings.log_level.lower())
    return 0


def _ui(args: argparse.Namespace) -> int:
    import logging

    import uvicorn

    from examgen.config import get_settings
    from examgen.ui.server import UI_DIST, create_ui_app

    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_ui_app(settings)
    if not (UI_DIST / "index.html").is_file():
        print("The page is not built yet: run `npm install` and `npm run build` in ui/ (or `npm run dev`).")
    print(f"Demo console: http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, workers=1, log_level="warning")
    return 0


def _demo(args: argparse.Namespace) -> int:
    from pathlib import Path

    from rich.console import Console

    from examgen.config import PROJECT_ROOT, get_settings
    from examgen.contract import GenerationRequest
    from examgen.ingest.service import ChromaKnowledgeBase
    from examgen.runtime.demo import run_demo
    from examgen.runtime.runner import GenerationRunner

    settings = get_settings()
    request = GenerationRequest.model_validate_json(Path(args.request).read_text(encoding="utf-8"))
    kb = ChromaKnowledgeBase(settings)
    runner = GenerationRunner(settings, kb)

    def read_line() -> str | None:
        try:
            return input("> ")
        except EOFError:
            return None

    try:
        run_demo(runner, request, console=Console(), out_dir=PROJECT_ROOT / "out",
                 read_line=read_line, verbose=args.verbose, quiet=args.quiet)
    finally:
        runner.shutdown()
    return 0


def _evaluate(args: argparse.Namespace) -> int:
    from datetime import date

    from pydantic import TypeAdapter, ValidationError

    from examgen.config import get_settings
    from examgen.contract import ExternalId
    from examgen.evaluation.novelty import load_pairs
    from examgen.evaluation.report import ReportContext
    from examgen.evaluation.retrieval import load_gold
    from examgen.evaluation.run import REPORT_PATH, evaluate, load_eval_requests
    from examgen.ingest.folder import ingest_course_folder, sample_course_dir
    from examgen.ingest.service import ChromaKnowledgeBase
    from examgen.llm import embeddings_id
    from examgen.ports import KnowledgeBaseError
    from examgen.runtime.runner import GenerationRunner

    try:
        course_id = TypeAdapter(ExternalId).validate_python(args.course)
    except ValidationError:
        print("Invalid course id.", file=sys.stderr)
        return 1

    settings = get_settings()
    if not settings.llm_model:
        print("Set LLM_MODEL in .env to run the evaluation.", file=sys.stderr)
        return 1
    if settings.llm_provider == "google_genai" or settings.embeddings_provider == "google":
        if settings.google_api_key is None or not settings.google_api_key.get_secret_value():
            print("Set GOOGLE_API_KEY in .env to run the evaluation.", file=sys.stderr)
            return 1

    try:
        folder = sample_course_dir(course_id)
        requests = [(name, request) for name, request in load_eval_requests() if request.course_id == course_id]
        gold = load_gold(folder / "retrieval_gold.json")
        pairs = load_pairs(folder / "novelty_pairs.json")
        kb = ChromaKnowledgeBase(settings)
        if kb.get_course(course_id) is None:
            ingest_course_folder(kb, course_id, folder)
        context = ReportContext(
            course_id=course_id, llm_model=settings.llm_model, embeddings=embeddings_id(settings),
            generated_on=date.today(), novelty_similar=settings.novelty_similar,
            novelty_too_similar=settings.novelty_too_similar,
        )
        runner = GenerationRunner(settings, kb)
        try:
            evaluate(runner=runner, kb=kb, context=context, requests=requests, gold=gold, pairs=pairs,
                     out_path=REPORT_PATH)
        finally:
            runner.shutdown()
    except (KnowledgeBaseError, OSError, ValueError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote the evaluation report to {REPORT_PATH}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m examgen",
        description=(
            "Multi-agent exam drafting service (LangChain + LangGraph). "
            "Outputs are drafts for instructor review; nothing is ever published."
        ),
    )
    parser.add_argument("--version", action="version", version=f"examgen {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>", required=True)

    p = sub.add_parser("ingest-sample", help="index the synthetic sample course shipped in sample_data/")
    p.add_argument("--course", default=DEFAULT_SAMPLE_COURSE, help="sample course id (default: %(default)s)")
    p.set_defaults(func=_ingest_sample)

    p = sub.add_parser("ingest", help="index a course folder laid out like sample_data/<course>/")
    p.add_argument("--course", required=True, help="course id")
    p.add_argument("--dir", required=True, help="folder with course.json and manifest.json (see sample_data/README.md)")
    p.set_defaults(func=_ingest)

    p = sub.add_parser("demo", help="run one generation in-process and print every message and state change")
    p.add_argument("--course", default=DEFAULT_SAMPLE_COURSE, help="course id (default: %(default)s)")
    p.add_argument("--request", required=True, help="path to a generation request JSON file")
    verbosity = p.add_mutually_exclusive_group()
    verbosity.add_argument("--verbose", action="store_true", help="print full message contents")
    verbosity.add_argument("--quiet", action="store_true", help="print node names only")
    p.set_defaults(func=_demo)

    p = sub.add_parser("ui", help="start the demo console: a web page that shows each graph step live")
    p.add_argument("--host", default="127.0.0.1", help="bind address (default: %(default)s; it has no auth)")
    p.add_argument("--port", type=int, default=8200, help="port (default: %(default)s)")
    p.set_defaults(func=_ui)

    p = sub.add_parser("serve", help="start the HTTP API (single worker)")
    p.add_argument("--host", default=None, help="bind address (default: HOST from .env)")
    p.add_argument("--port", type=int, default=None, help="port (default: PORT from .env)")
    p.set_defaults(func=_serve)

    p = sub.add_parser("eval", help="run the evaluation suite and write docs/evaluation.md")
    p.add_argument("--course", default=DEFAULT_SAMPLE_COURSE, help="course id (default: %(default)s)")
    p.set_defaults(func=_evaluate)

    p = sub.add_parser("export-schema", help="write the HTTP contract's JSON Schema to contract/schema/")
    p.add_argument("--out", default=None, help="output folder (default: contract/schema/)")
    p.set_defaults(func=_export_schema)

    p = sub.add_parser("export-graph", help="write the compiled graph as Mermaid to docs/graph.mmd")
    p.add_argument("--out", default=None, help="output file (default: docs/graph.mmd)")
    p.set_defaults(func=_export_graph)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except NotImplementedError as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
