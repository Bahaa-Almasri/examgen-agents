# Evaluation

| Setting | Value |
| --- | --- |
| Course | db101 |
| LLM model | gemini-3.5-flash-lite |
| Embeddings | fastembed:BAAI/bge-small-en-v1.5 |
| Generated on | 2026-12-06 |
| Similar threshold | 0.80 |
| Too similar threshold | 0.90 |

## Generation runs

| Metric | Value |
| --- | --- |
| Runs | 5 |
| Completed | 5 |
| Contract valid | 100.0% |
| Exact question mix | 100.0% |
| Difficulty within one question | 100.0% |
| Exact marks | 100.0% |
| Grounding | 100.0% |
| Mean novelty similarity | 0.78 |
| Maximum novelty similarity | 0.94 |
| Novelty verdict OK | 60.0% |
| First-pass approval | 0.0% |
| Mean revision rounds | 1.40 |
| Valid MCQ keys | 100.0% |
| Mean LLM calls | 26.40 |
| Mean total tokens | 82989.60 |
| Mean seconds | 201.79 |

| Request | Status | Contract valid | Questions | Exact question mix | Difficulty within one | Exact marks | Grounding | Mean similarity | Max similarity | Novelty OK | First-pass approval | Revision rounds | MCQ keys valid | LLM calls | Tool calls | Input tokens | Output tokens | Seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| final_integrity_and_transactions | Completed | yes | 6 | n/a | n/a | yes | 100.0% | 0.84 | 0.94 | 33.3% | no | 2 | yes | 33 | 24 | 99982 | 8000 | 262.59 |
| midterm_normalization | Completed | yes | 4 | yes | yes | yes | 100.0% | 0.80 | 0.84 | 50.0% | no | 1 | yes | 21 | 16 | 60517 | 5471 | 158.84 |
| midterm_sql_joins | Completed | yes | 5 | yes | yes | yes | 100.0% | 0.71 | 0.78 | 100.0% | no | 1 | yes | 29 | 21 | 90625 | 7321 | 218.17 |
| quiz_er_and_keys | Completed | yes | 4 | yes | yes | yes | 100.0% | 0.76 | 0.81 | 50.0% | no | 1 | yes | 22 | 20 | 64854 | 5016 | 165.28 |
| quiz_sql_filters | Completed | yes | 3 | yes | yes | yes | 100.0% | 0.80 | 0.85 | 66.7% | no | 2 | n/a | 27 | 21 | 68575 | 4587 | 204.08 |

## Retrieval quality

| Metric | Value |
| --- | --- |
| hit@1 | 83.3% |
| hit@4 | 100.0% |

| ID | Query | Expected document | Rank |
| --- | --- | --- | --- |
| g01 | How do I model something that can only be identified together with the thing that owns it? | lec-01 | 1 |
| g02 | Difference between every entity having to take part in a relationship and only some of them | lec-01 | 1 |
| g03 | What happens to the referencing rows when the parent row they point to is removed? | lec-02 | 1 |
| g04 | How to turn a many-to-many relationship from the diagram into tables | lec-02 | 1 |
| g05 | Why does comparing a column with NULL using the equals sign never match any row? | lec-03 | 2 |
| g06 | Defining a new table with a default value and a check on a column | lec-03 | 1 |
| g07 | Keep the members who have no matching loans when combining two tables | lec-04 | 1 |
| g08 | Filtering groups by a count after the rows have been grouped | lec-04 | 1 |
| g09 | Procedure for finding every attribute that a set of attributes determines | lec-05 | 1 |
| g10 | Splitting a table into two without getting extra rows back when joining them again | lec-05 | 2 |
| g11 | Checking whether an interleaving of transactions is equivalent to running them one at a time | lec-06 | 1 |
| g12 | Older transactions get priority when waiting for locks so that deadlocks cannot form | lec-06 | 1 |

## Novelty threshold calibration

| Metric | Value |
| --- | --- |
| Minimum paraphrase similarity | 0.82 |
| Maximum unrelated similarity | 0.68 |
| Separable | yes |

| Threshold | In use | Suggested |
| --- | --- | --- |
| Similar | 0.80 | 0.73 |
| Too similar | 0.90 | 0.77 |

| ID | Label | Source ID | Similarity |
| --- | --- | --- | --- |
| n01 | paraphrase | b-106 | 0.93 |
| n02 | unrelated | b-106 | 0.59 |
| n03 | paraphrase | b-206 | 0.94 |
| n04 | unrelated | b-206 | 0.65 |
| n05 | paraphrase | b-306 | 0.95 |
| n06 | unrelated | b-306 | 0.57 |
| n07 | paraphrase | b-506 | 0.82 |
| n08 | unrelated | b-506 | 0.52 |
| n09 | paraphrase | b-607 | 0.91 |
| n10 | unrelated | b-607 | 0.57 |
| n11 | paraphrase | m25-04 | 0.87 |
| n12 | unrelated | m25-04 | 0.62 |
| n13 | paraphrase | m25-08 | 0.85 |
| n14 | unrelated | m25-08 | 0.68 |
| n15 | paraphrase | m25-10 | 0.83 |
| n16 | unrelated | m25-10 | 0.50 |
| n17 | paraphrase | f25-04 | 0.93 |
| n18 | unrelated | f25-04 | 0.51 |
| n19 | paraphrase | f25-10 | 0.92 |
| n20 | unrelated | f25-10 | 0.55 |
