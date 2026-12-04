# Sample data

All sample content is synthetic and written for this project. No real course or student data.

`db101/` is a fictional course, "DB101 Introduction to Database Systems", with six units: ER Modeling;
Relational Model & Keys; SQL Basics; SQL Joins & Aggregation; Normalization; Transactions & Concurrency. The
names, organizations, emails and numbers in it are invented.

## Layout

```
db101/
  course.json              course details and units (PUT /v1/courses/{courseId} body)
  manifest.json            what to ingest: documents with their upload fields, and question sets
  lectures/                the six lecture files that get ingested, one per unit
    lec-01.md  lec-03.md  lec-04.md  lec-05.md
    lec-02.pptx            rendered from sources/lec-02.md
    lec-06.pdf             rendered from sources/lec-06.md
  sources/                 Markdown sources of the PPTX and PDF lectures (not ingested)
  banks/db101-bank.json    45 bank questions (PUT .../question-sets/{externalId} body, kind Bank)
  past_exams/
    midterm-fall-2025.json 13 questions in 4 problems, 50 marks (kind PastExam)
    final-fall-2025.json   15 questions in 5 problems, 100 marks (kind PastExam)
  retrieval_gold.json      12 queries with the lecture each should find first (evaluation)
```

## manifest.json

`ingest` and `ingest-sample` read the manifest instead of guessing from file names:

```json
{
  "documents": [
    { "file": "lectures/lec-01.md", "externalId": "lec-01", "kind": "Lecture",
      "title": "Lecture 1 — Entity-Relationship Modeling", "unit": "ER Modeling" }
  ],
  "questionSets": [
    { "file": "banks/db101-bank.json", "externalId": "db101-bank" }
  ]
}
```

- A `documents` entry is the multipart form of `POST /v1/courses/{courseId}/documents` (`externalId`, `kind`,
  `title`, optional `unit`) plus `file`, the path of the file relative to the course folder.
- A `questionSets` entry names a question-set body (`kind`, `title`, `examType`, `heldOn`, `questions`) and
  the `externalId` to store it under.
- Paths are relative to the course folder, and every `unit` is one of the course's units.

## What the data covers

- **Lectures**: 1,200 to 1,800 words each, accurate and original. A small community library is the running
  example through most of them.
- **Bank**: every unit has MCQ, TrueFalse and FreeForm questions at Easy, Medium and Hard. MCQs have four options
  with one correct; FreeForm questions have a model answer and a marking rubric. No marks, no figures.
- **Past exams**: questions grouped into problems (number, label and shared intro repeated on each question),
  with `gradeWeight` on every question. The final has one question that refers to a figure (`hasFigures`), which
  search and bank reuse leave out.
- **Retrieval gold set**: two paraphrased queries per lecture; none shares a run of six words with its
  lecture.

All question text is plain text (no Markdown, HTML or LaTeX), and `tests/test_sample_data.py` checks the shape,
coverage and marks of every file.

## Regenerating the PPTX and PDF

Edit the Markdown in `db101/sources/`, then run:

```bash
python scripts/make_sample_files.py
```

The output is deterministic. A test fails if the committed `lec-02.pptx` or `lec-06.pdf` no longer matches its
source.
