"""Retrieval quality: does ``search_chunks`` find the lecture each gold query is about?

The gold file is ``sample_data/db101/retrieval_gold.json``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from examgen.ports import KnowledgeBase

@dataclass(frozen=True)
class GoldQuery:
    id: str
    query: str
    expected_document_id: str


@dataclass(frozen=True)
class QueryResult:
    query: GoldQuery
    document_ids: list[str] = field(default_factory=list)  # documents of the returned chunks, best first, no repeats

    @property
    def rank(self) -> int | None:
        """1-based position of the expected document in ``document_ids``, or None when it was not found."""
        try:
            return self.document_ids.index(self.query.expected_document_id) + 1
        except ValueError:
            return None


@dataclass(frozen=True)
class RetrievalQuality:
    k: int
    results: list[QueryResult]
    hit_at_1: float      # share of queries whose first chunk comes from the expected document
    hit_at_k: float      # share of queries with the expected document among the k chunks


def load_gold(path: Path) -> list[GoldQuery]:
    """Read a gold file (``{"queries": [{"id", "query", "expectedDocumentId"}]}``) in file order."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [GoldQuery(id=item["id"], query=item["query"], expected_document_id=item["expectedDocumentId"])
            for item in data["queries"]]


def retrieval_quality(kb: KnowledgeBase, course_id: str, gold: Sequence[GoldQuery], k: int = 4) -> RetrievalQuality:
    """Run every gold query through ``kb.search_chunks(course_id, query, k=k)`` and score the results.

    No gold queries: hit rates are 0.0.
    """
    results: list[QueryResult] = []
    for item in gold:
        matches = kb.search_chunks(course_id, item.query, k=k)
        document_ids = list(dict.fromkeys(match.document_id for match in matches))
        results.append(QueryResult(query=item, document_ids=document_ids))
    count = len(results)
    hit_at_1 = sum(result.rank == 1 for result in results) / count if count else 0.0
    hit_at_k = sum(result.rank is not None and result.rank <= k for result in results) / count if count else 0.0
    return RetrievalQuality(k=k, results=results, hit_at_1=hit_at_1, hit_at_k=hit_at_k)
