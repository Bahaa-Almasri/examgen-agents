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

    p = sub.add_parser("serve", help="start the HTTP API (single worker)")
    p.add_argument("--host", default=None, help="bind address (default: HOST from .env)")
    p.add_argument("--port", type=int, default=None, help="port (default: PORT from .env)")
    p.set_defaults(func=_serve)

    p = sub.add_parser("eval", help="run the evaluation suite and write docs/evaluation.md")
    p.add_argument("--course", default=DEFAULT_SAMPLE_COURSE, help="course id (default: %(default)s)")
    p.set_defaults(func=_not_ready("eval", 9))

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
