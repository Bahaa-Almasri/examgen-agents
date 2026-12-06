# examgen-agents

A multi-agent exam drafting service built with LangChain and LangGraph.

An instructor describes the exam they want (type, length, marks, units, question mix, difficulty and
free-text guidance). Four LLM agents (a Request Analyst, an Exam Planner, a Question Author and a Quality
Reviewer) then draft a new exam grounded in the course's lectures, question banks and past exams, using
vector search over them. The instructor can send feedback, and the same generation continues from its
checkpointed state instead of starting over.

> **The output is always a draft.** It is meant for instructor review and editing on the host platform before
> anything reaches students. The host must require an instructor to review and accept it. This service never
> publishes anything.
>
> **Responses contain answer keys** (`isCorrect`, `correctAnswer`, `answerFormat`). Treat them as
> instructor-only data.

## Status

| Part | State |
|---|---|
| HTTP contract (`examgen/contract.py`, fixtures, JSON Schema) | done |
| LLM layer: Gemini models, shared rate limiter, retries (`examgen/llm.py`) | done |
| Agents and graph: state, schemas, prompts, nodes, routers, assembly (`examgen/graph/`) | done |
| Generation runner (`examgen/runtime/runner.py`) | done |
| HTTP API and `serve` (`examgen/api/`) | done |
| Knowledge base: loaders, chunking, Chroma index, registry, `ingest`, `ingest-sample` | done |
| Tools: `search_lectures`, `search_question_bank`, `course_catalog` | done |
| Tool: `check_novelty` (and threshold calibration) | done |
| Tool: `calculate` | done |
| Sample course `sample_data/db101/`: lectures, bank, past exams, retrieval gold set | done |
| CLI demo with the message printer, demo script (`docs/demo-script.md`) | done |
| Evaluation metrics, report and CLI | done |
| Demo console: React UI over the running graph (`examgen/ui/`, `ui/`) | done |

## Prerequisites

- Python 3.11 or 3.12
- A free Google Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) (needed only for
  generation; ingestion and retrieval run without one)
- Node.js 20.19+ or 22.12+, only to build the demo console

## Setup

PowerShell (Windows):

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # then edit .env
```

bash (macOS / Linux / Git Bash):

```bash
python3.11 -m venv .venv
source .venv/bin/activate        # Git Bash on Windows: source .venv/Scripts/activate
python -m pip install -r requirements.txt
cp .env.example .env             # then edit .env
```

In `.env`, set at least `LLM_MODEL`, `GOOGLE_API_KEY` and `AGENT_SERVICE_KEY`. Every setting is documented
in `.env.example`. Never commit `.env`.

## Usage

```bash
python -m examgen --help
```

| Command | What it does |
|---|---|
| `ingest-sample` | Index the synthetic sample course in `sample_data/` |
| `ingest` | Index a course folder |
| `demo` | Run a generation in-process, printing every message, state change and checkpoint |
| `serve` | Start the HTTP API on `HOST:PORT` (one worker) |
| `ui` | Start the demo console on `127.0.0.1:8200` |
| `eval` | Run the evaluation and write `docs/evaluation.md` |
| `export-schema` | Write the HTTP contract's JSON Schema to `contract/schema/` |
| `export-graph` | Write the compiled graph as Mermaid to `docs/graph.mmd` |

## Demo console

A browser UI that runs the graph in-process and shows each step as it happens. It is for demonstrations and
debugging and is not part of the HTTP API.

Run these from the `examgen-agents` folder, one line at a time (Windows PowerShell 5.1 does not accept `&&`):

```bash
cd ui
npm install
npm run build
cd ..
python -m examgen ingest-sample   # once
python -m examgen ui              # then open http://127.0.0.1:8200
```

To work on the UI itself, keep `python -m examgen ui` running and start `npm run dev` in `ui/`. Vite serves
the page on port 5173 and forwards `/ui-api` to the console.

The left panel holds five ready exam requests (the files in `examples/requests/`), each shown with the
instructor's prompt. Opening one shows the full request as an instructor would fill it in (instructions, exam
type, length, marks, units, question mix, course material); it can be edited, or written from scratch, before
pressing **Generate exam**. During the run, a banner keeps the request, any feedback turns, the outcome and a
plain-language description of the current step on screen. Once a run ends, the left panel offers a feedback box
with suggested messages. Each tab covers one part of the system:

| Tab | What it shows |
|---|---|
| Agents at work | The compiled graph with one lane per agent, the path walked so far, a step timeline and the selected step's detail |
| Course material | Every indexed lecture with its chunks, every question bank and past exam with its questions, the vector store settings, and uploads of new lectures or question sets (embedded and searchable at once; examples in `examples/material/`) |
| Tools & RAG | Every tool call (chosen by a model or made by code) with its arguments and result, and a search box over the same Chroma index |
| Messages | Each agent's history: System, Human, AI (with tool calls) and Tool messages, linked by `tool_call_id` |
| State & checkpoints | The thread's checkpoint history and the state at each checkpoint, with changed fields highlighted |
| Structured output | Every validated output, its JSON and its Pydantic JSON Schema |
| Routing | Each router call with the state it read and the branch it took, and the paths each run covered |
| The exam | The assembled draft with its answer key and quality report |

The replay bar steps through a finished run (← and →, space to play), and keys 1 to 8 switch tabs.
`?compose=quiz` (or `midterm`, `clarify`, `reject`, `precheck`) opens a ready request when the page loads. Finished
turns are saved to `out/ui-runs/` and listed under Runs, so they can be reopened without calling the model.
If a run fails part-way (for example when the model's connection keeps dropping after the retries), the left
panel offers to resume it from its last checkpoint: only the step that failed and the ones after it run again.

## How it works

One generation is one LangGraph thread (`thread_id = generationId`) with an in-memory checkpointer. The
graph (`docs/graph.mmd`) has 19 nodes:

```
load_context ─┬─> intake ─┬─> planner_prepare ─> planner ⇄ planner_tools ─> plan_finalize
              │           ├─> finish_clarify                                     │
              │           └─> finish_reject                                      v
              ├─> interpret_feedback ─> (author_prepare | planner_prepare | finish_clarify)
              └─> finish_clarify (blocking pre-check, no LLM call)
author_prepare ─> author ⇄ author_tools ─> author_finalize ─> (next problem | reviewer_prepare)
reviewer_prepare ─> reviewer ⇄ reviewer_tools ─> review_finalize ─> (assemble | queue_revisions ─> author_prepare)
```

| Agent | Nodes | Tools | Structured output |
|---|---|---|---|
| Request Analyst | `intake`, `interpret_feedback` | none (catalog summary injected) | `IntakeResult`, `FeedbackPlan` |
| Exam Planner | `planner`, `planner_tools`, `plan_finalize` | `course_catalog`, `search_lectures`, `search_question_bank` | `ExamPlan` |
| Question Author | `author_prepare`, `author`, `author_tools`, `author_finalize` | `search_lectures`, `search_question_bank`, `calculate` | `ProblemDraft` (one per problem) |
| Quality Reviewer | `reviewer_prepare`, `reviewer`, `reviewer_tools`, `review_finalize` | `search_lectures`, `check_novelty`, `calculate` | `ReviewReport` |

- **State** (`examgen/graph/state.py`): a Pydantic model with one scoped message history per agent, typed
  hand-offs (`plan`, `problem_drafts`, `review`, `revision_notes`), and reducers for merging drafts and summing
  usage. The Author's history is reset for each problem, the Reviewer's for each round.
- **Structured output** (`examgen/graph/agents.py`): every agent's final answer is validated against its
  schema with the run's context (requested mix, units, citations the tools really returned). One repair
  attempt with the validation errors, then the step fails cleanly.
- **Safeguards**: deterministic pre-checks before the Analyst (unknown units, contradictory numbers, a course
  without material); instructor text and retrieved passages fenced as untrusted; tools scoped to the course;
  novelty re-checked by code on the questions' actual text, with `TooSimilar` forcing a revision; tool rounds
  capped (Planner 4, Author 3, Reviewer 3) and revision rounds capped (`MAX_REVISION_ROUNDS`).
- **Assembly** (`examgen/graph/assemble.py`): deterministic. Marks are split to `totalMarks` exactly, TrueFalse
  options are canonical, markup is removed, citations are resolved, and problems still failing review stay
  in the draft with Warning issues.

## HTTP API

Start the service with `python -m examgen serve`. Interactive docs are at `http://127.0.0.1:8100/docs`.
Every endpoint except `/health` needs the `X-Service-Key` header; errors are `application/problem+json`.

```bash
BASE=http://127.0.0.1:8100
KEY=<your AGENT_SERVICE_KEY>

curl $BASE/health

# courses
curl -X PUT $BASE/v1/courses/db101 -H "X-Service-Key: $KEY" -H "Content-Type: application/json" \
     -d @sample_data/db101/course.json
curl $BASE/v1/courses/db101 -H "X-Service-Key: $KEY"
curl -X DELETE $BASE/v1/courses/db101 -H "X-Service-Key: $KEY"

# documents (multipart; replaces an earlier document with the same externalId)
curl -X POST $BASE/v1/courses/db101/documents -H "X-Service-Key: $KEY" \
     --form-string externalId=lec-05 --form-string kind=Lecture \
     --form-string "title=Lecture 5 — Normalization" --form-string unit=Normalization \
     -F file=@sample_data/db101/lectures/lec-05.md
curl $BASE/v1/courses/db101/documents -H "X-Service-Key: $KEY"
curl -X DELETE $BASE/v1/courses/db101/documents/lec-05 -H "X-Service-Key: $KEY"

# question sets (banks and past exams)
curl -X PUT $BASE/v1/courses/db101/question-sets/midterm-fall-2025 -H "X-Service-Key: $KEY" \
     -H "Content-Type: application/json" -d @sample_data/db101/past_exams/midterm-fall-2025.json
curl $BASE/v1/courses/db101/question-sets -H "X-Service-Key: $KEY"
curl -X DELETE $BASE/v1/courses/db101/question-sets/midterm-fall-2025 -H "X-Service-Key: $KEY"

# generations: start (202), poll until the status is not Running, send feedback (202), poll again
curl -X POST $BASE/v1/generations -H "X-Service-Key: $KEY" -H "Content-Type: application/json" \
     -d @contract/examples/generation-request.quiz.json
curl $BASE/v1/generations/<generationId> -H "X-Service-Key: $KEY"
curl -X POST $BASE/v1/generations/<generationId>/feedback -H "X-Service-Key: $KEY" \
     -H "Content-Type: application/json" -d @contract/examples/feedback-request.revision.json
curl $BASE/v1/generations/<generationId>/messages -H "X-Service-Key: $KEY"
```

Feedback is accepted only when a generation is `Completed` or `NeedsClarification` (otherwise `409`). When
`MAX_CONCURRENT_GENERATIONS` turns are already running, new ones get `429` with `Retry-After`.

## HTTP contract

`examgen/contract.py` defines every request and response body (contract version `1.0`): camelCase property
names, PascalCase enum values, and exact limits. `contract/schema/` holds the JSON Schema generated from it
(`python -m examgen export-schema`), and `contract/examples/` holds request and response fixtures.

Generated text is plain text only: no Markdown, HTML, LaTeX or `[[name:value]]` template placeholders. Marks
are decimals with at most 2 places, and a draft's `gradeWeight`s always sum exactly to the requested
`totalMarks`.

Ingested questions whose text contains a template placeholder are treated as figure questions
(`hasFigures`): they stay out of search results and bank reuse, still count for novelty checks, and are
reported in the question set's `warnings`.

## Sample data

`sample_data/db101/` is a synthetic course with six units: six lectures (four Markdown, one PPTX, one PDF), a
45-question bank, a midterm and a final with problem grouping and marks, and 12 retrieval queries for the
evaluation. `manifest.json` lists what to ingest, and `sample_data/README.md` describes every file. The PPTX and
PDF are rendered from Markdown with `python scripts/make_sample_files.py`.

## Data and privacy

All sample content is synthetic and written for this project. No real course or student data.
Requests carry no personal data; `requestedBy` is an opaque id that is only logged. Logs never include
document text at INFO level, and error responses never include internal details.

## Known limitations

- Generations and their checkpoints live in process memory: after a restart they are gone (`404`). Run a
  single worker.
- Questions are text only: no images or figures.
- The 10-minute generation timeout is checked between graph steps, so one slow LLM call can overrun it.
- Free-tier Gemini quotas are small: the client-side limiter (`LLM_MAX_RPM`) spaces calls out, and a used-up
  daily quota fails the generation with a clear message.

## Attribution

Built on LangGraph, LangChain (`langchain-core`, `langchain-google-genai`, `langchain-text-splitters`), Chroma,
FastEmbed, FastAPI, Uvicorn, Pydantic, pypdf, python-docx, python-pptx and Rich. The language model is Google Gemini through its API.
