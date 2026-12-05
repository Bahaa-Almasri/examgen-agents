# Exam generation demo

The command-line demo runs the same in-process generation graph used by the exam service and displays
each agent transition and checkpoint. The generated exam and its answers are drafts for instructor review.

## Preparation

1. Configure the Gemini key in the ignored local `.env`.
2. Install the project dependencies.
3. Once ingestion is available, run `python -m examgen ingest-sample`.

## A normal generation and revision

```sh
python -m examgen demo --request examples/requests/quiz_happy.json
```

Show the Request Analyst, Exam Planner, Question Author and Quality Reviewer, and point out tool calls
and the checkpoint lines. Review the resulting draft, then enter:

```
:state
:history
:messages ExamPlanner
:draft
Rewrite problem 2 with a different scenario and keep the marks unchanged.
:state
:export out/demo-revised.json
:quit
```

The feedback should continue the same generation thread. Look for the turn and draft version increasing
from 1 to 2 when the revised exam completes.

## Other scenarios

- `midterm_mirror_last_year.json`: produces a new midterm patterned on a previous exam's structure.
- `vague_or_unknown_unit.json`: asks for clarification about the unknown unit.
- `offtopic_or_injection.json`: rejects a request outside exam drafting.

Use `--verbose` for complete step messages and `--quiet` for one line per step.
Each latest generation response is saved in the ignored `out/` folder.
