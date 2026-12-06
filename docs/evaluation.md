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
| Minimum paraphrase similarity | 0.818 |
| Maximum unrelated similarity | 0.681 |
| Maximum related similarity | 0.899 |
| Separable | yes |

| Threshold | In use | Suggested |
| --- | --- | --- |
| Similar | 0.80 | 0.80 |
| Too similar | 0.90 | 0.90 |

Pairs at or above the thresholds in use. Paraphrases should reach them; related pairs (a new question on the same concept) should stay below Too similar, and unrelated pairs below Similar.

| Label | At or above Similar | At or above Too similar |
| --- | --- | --- |
| paraphrase | 10 of 10 | 6 of 10 |
| related | 1 of 10 | 0 of 10 |
| unrelated | 0 of 10 | 0 of 10 |

| ID | Label | Source ID | Similarity |
| --- | --- | --- | --- |
| n01 | paraphrase | b-106 | 0.926 |
| n02 | unrelated | b-106 | 0.591 |
| n03 | paraphrase | b-206 | 0.941 |
| n04 | unrelated | b-206 | 0.652 |
| n05 | paraphrase | b-306 | 0.947 |
| n06 | unrelated | b-306 | 0.571 |
| n07 | paraphrase | b-506 | 0.818 |
| n08 | unrelated | b-506 | 0.518 |
| n09 | paraphrase | b-607 | 0.911 |
| n10 | unrelated | b-607 | 0.571 |
| n11 | paraphrase | m25-04 | 0.871 |
| n12 | unrelated | m25-04 | 0.620 |
| n13 | paraphrase | m25-08 | 0.849 |
| n14 | unrelated | m25-08 | 0.681 |
| n15 | paraphrase | m25-10 | 0.827 |
| n16 | unrelated | m25-10 | 0.501 |
| n17 | paraphrase | f25-04 | 0.925 |
| n18 | unrelated | f25-04 | 0.509 |
| n19 | paraphrase | f25-10 | 0.921 |
| n20 | unrelated | f25-10 | 0.548 |
| n21 | related | b-106 | 0.694 |
| n22 | related | b-206 | 0.780 |
| n23 | related | b-306 | 0.702 |
| n24 | related | b-506 | 0.899 |
| n25 | related | b-607 | 0.657 |
| n26 | related | m25-04 | 0.713 |
| n27 | related | m25-08 | 0.728 |
| n28 | related | m25-10 | 0.618 |
| n29 | related | f25-04 | 0.699 |
| n30 | related | f25-10 | 0.757 |
