# examgen-agents

A multi-agent exam drafting service built with LangChain and LangGraph.

An instructor describes the exam they want (type, length, marks, units, question mix, difficulty and
free-text guidance). Four LLM agents (a Request Analyst, an Exam Planner, a Question Author and a Quality
Reviewer) then draft a new exam grounded in the course's lectures, question banks and past exams, using
vector search over them. The instructor can send feedback, and the same generation continues from its
checkpointed state instead of starting over.

> **The output is always a draft.** It is meant for instructor review and editing on the host platform before
> anything reaches students. This service never publishes anything.
>
> **Responses contain answer keys** (`isCorrect`, `correctAnswer`, `answerFormat`). Treat them as
> instructor-only data.

**Status:** under construction (build phase 0: scaffold). Sections marked *TBD* are filled in as the build
progresses.

## Prerequisites

- Python 3.11 or 3.12
- A free Google Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) (needed only for
  generation; ingestion, retrieval and the unit tests run without one)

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

In `.env`, set at least `LLM_MODEL` and `GOOGLE_API_KEY`. Every setting is documented in `.env.example`.
Never commit `.env`.

## Usage

```bash
python -m examgen --help
```

| Command | What it does |
|---|---|
| `ingest-sample` | Index the synthetic sample course in `sample_data/` *(TBD)* |
| `ingest` | Index a course folder *(TBD)* |
| `demo` | Run a generation in-process, printing every message, state change and checkpoint *(TBD)* |
| `serve` | Start the HTTP API *(TBD)* |
| `eval` | Run the evaluation and write `docs/evaluation.md` *(TBD)* |
| `export-schema` | Write the HTTP contract's JSON Schema to `contract/schema/` |

## HTTP contract

`examgen/contract.py` defines every request and response body (contract version `1.0`): camelCase property
names, PascalCase enum values, and exact limits. `contract/schema/` holds the JSON Schema generated from it
(`python -m examgen export-schema`; a test fails if the files are stale), and `contract/examples/` holds
request and response fixtures that the tests validate.

Generated text is plain text only: no Markdown, HTML or LaTeX. Marks are decimals with at most 2 places, and a
draft's `gradeWeight`s always sum exactly to the requested `totalMarks`.

## Tests

```bash
python -m pytest            # unit tests, no API key needed
python -m pytest -m live    # end-to-end against Gemini, needs GOOGLE_API_KEY  (TBD)
```

## Data and privacy

All sample content is synthetic and written for this project. No real course or student data.
Requests carry no personal data; `requestedBy` is an opaque id that is only logged.

## Known limitations

*TBD*

## Attribution

*TBD*
