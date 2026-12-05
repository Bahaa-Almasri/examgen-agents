"""Interactive demo for generating and revising exams on one graph thread."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from examgen.contract import AgentName, ExamDraft, Generation, GenerationRequest, GenerationStatus, QuestionType
from examgen.runtime.printer import StepPrinter

if TYPE_CHECKING:
    from rich.console import Console
    from examgen.runtime.runner import GenerationRunner

COMMANDS = (":state", ":history", ":messages", ":draft", ":export", ":quit")


def render_exam(draft: ExamDraft, console: Console) -> None:
    def show(text: str) -> None:
        console.print(text, markup=False, highlight=False)

    show(f"{draft.exam_title} | {draft.exam_type.value} | {draft.duration_minutes} min | {draft.total_marks} marks")
    if draft.student_instructions:
        show(draft.student_instructions)
    for problem in draft.problems:
        show(f"\n{problem.problem_number}. {problem.problem_label}")
        if problem.problem_intro:
            show(problem.problem_intro)
        for question in problem.questions:
            show(f"  {question.key}: {question.question_text} ({question.grade_weight} marks)")
            for option in sorted(question.options, key=lambda item: item.order_index):
                show(f"    [{'x' if option.is_correct else ' '}] {option.option_text}")
            if question.question_type == QuestionType.FreeForm:
                show(f"    Model answer: {question.correct_answer}")
                if question.answer_format:
                    show(f"    Rubric: {question.answer_format}")
    for warning in draft.warnings:
        show(f"Warning: {warning}")


def run_demo(runner: GenerationRunner, request: GenerationRequest, *, console: Console, out_dir: Path,
             read_line: Callable[[], str | None], verbose: bool = False, quiet: bool = False) -> Generation:
    def show(text: str) -> None:
        console.print(text, markup=False, highlight=False)

    def save(response: Generation, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(response.to_json_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    def outcome(response: Generation) -> None:
        show(f"Status: {response.status.value}")
        if response.draft:
            render_exam(response.draft, console)
        elif response.clarification:
            for question in response.clarification.questions:
                show(f"Clarification: {question}")
        elif response.rejection:
            show(f"Rejection: {response.rejection.reason}")
        elif response.error:
            show(f"Error: {response.error}")

    printer = StepPrinter(console, verbose=verbose, quiet=quiet)
    generation = runner.run_sync(request, on_step=printer)
    gid = generation.generation_id
    destination = out_dir / f"{gid}.json"
    outcome(generation)
    save(generation, destination)
    show(f"Saved {destination}")
    show("Commands: " + ", ".join(COMMANDS) + "; type feedback to revise the draft.")
    while True:
        line = read_line()
        if line is None:
            break
        line = line.strip()
        if not line:
            continue
        command, _, argument = line.partition(" ")
        argument = argument.strip()
        if command == ":quit":
            break
        if command == ":state":
            state = runner.state(gid)
            plan_size = len(state.plan.problems) if state.plan else 0
            show(f"status: {generation.status.value} | turn: {state.turn} | draft_version: {state.draft_version} "
                 f"| revision_round: {state.revision_round} | plan: {plan_size} problems "
                 f"| problem_drafts: {len(state.problem_drafts)} | usage: {state.usage.model_dump_json()}")
        elif command == ":history":
            for checkpoint in runner.history(gid):
                cid = (checkpoint.config or {}).get("configurable", {}).get("checkpoint_id")
                step = (checkpoint.metadata or {}).get("step")
                show(f"CHECKPOINT id={cid} step={step} next={checkpoint.next}")
        elif command == ":messages":
            try:
                agent = AgentName(argument)
            except ValueError:
                show("Valid agents: " + ", ".join(a.value for a in AgentName))
                continue
            for trace in runner.messages(gid).agents:
                if trace.agent == agent:
                    for message in trace.messages:
                        show(message.model_dump_json(indent=2))
        elif command == ":draft":
            if generation.draft:
                render_exam(generation.draft, console)
            else:
                show("No draft is available.")
        elif command == ":export":
            if not argument:
                show("Usage: :export <path>")
            else:
                try:
                    save(generation, Path(argument))
                    show(f"Exported {argument}")
                except OSError as error:
                    show(f"Could not export: {error}")
        elif line.startswith(":"):
            show("Commands: " + ", ".join(COMMANDS))
        elif generation.status not in (GenerationStatus.Completed, GenerationStatus.NeedsClarification):
            show(f"Feedback is unavailable while the generation is {generation.status.value}.")
        else:
            previous = generation
            generation = runner.feedback_sync(gid, line, on_step=printer)
            show(f"turn {previous.turn}\u2192{generation.turn} | draft_version "
                 f"{previous.draft_version}\u2192{generation.draft_version}")
            outcome(generation)
            save(generation, destination)
    return generation
