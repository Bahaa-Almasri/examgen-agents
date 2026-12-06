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

## Demo console

The console (`python -m examgen ui`, see the README) shows the same run in a browser, one tab per part of the
system. Build it and ingest the sample course before recording, then open http://127.0.0.1:8200.

A flow that covers every part, in order:

1. **Multi-agent workflow.** Open *Quiz on normalization and SQL joins*: the request form shows what the
   instructor asks for (read the instructions aloud), then press **Generate exam**. The banner keeps the request
   on screen and describes each step in plain words. The highlighted node moves across the agent lanes while the
   timeline fills in. Click a timeline row to show that step's agent, messages, routing decision and checkpoint.
2. **Tools and vector RAG.** On *Course material*, show what is indexed: the lectures split into chunks and
   the question bank and past exams. Upload `examples/material/lec-07-recovery.md` (unit Transactions &
   Concurrency) and search “write-ahead log” in the playground: the new lecture is now the top hit. On *Tools & RAG*, pick a `search_lectures` call: the AIMessage asks for the
   tool, the ToolNode runs it, and the ToolMessage returns the retrieved chunks. Then open the playground, run a
   preset query, and point out the embedding size and the cosine scores.
3. **Message types.** On *Messages*, pick an agent and scroll through its System, Human, AI and Tool
   messages. Each tool result is linked to its call by `tool_call_id`.
4. **State and checkpoints.** On *State & checkpoints*, pick a checkpoint; the fields that changed are
   highlighted. Send one of the suggested feedback messages from the left panel: turn 2 runs on the same
   `thread_id`, goes `load_context → interpret_feedback`, and keeps the earlier plan and drafts.
5. **Structured output.** On *Structured output*, step through IntakeResult, ExamPlan, ProblemDraft,
   ReviewReport and FeedbackPlan, and open the JSON Schema of one of them.
6. **Conditional routing.** On *Routing*, show the router calls and the branch each one took. Then
   run the *off-topic*, *unknown unit* and *no sources* scenarios; answer the clarifying question with the
   suggested reply. The coverage table at the top gains a row per run and ticks the paths each one took.
7. **Result.** Finish on *The exam*.

A full generation makes about 20 to 35 model calls, and `LLM_MAX_RPM` spaces them out (8 per minute by default),
so it takes about 2.5 to 4.5 minutes (see `docs/evaluation.md`); a feedback turn is shorter.
The off-topic and unknown-unit scenarios make one call, and the no-sources scenario makes none. Every finished
turn is saved and listed under Runs: reopen it and use the replay bar (← and →, space to play) to narrate
without calling the model again. Keys 1 to 8 switch tabs.

If a run fails part-way, press **Resume from the last checkpoint** on the left: it continues from the step
that failed instead of starting over, which is also a good moment to point out checkpointing.
