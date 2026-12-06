"""Evaluate semantic similarity on labelled question pairs and recommend thresholds.

Pair labels:

- ``paraphrase``: the same question reworded. Should reach ``Similar``, and ideally ``TooSimilar``.
- ``related``: a new question on the same concept. A legitimate exam question: must stay below ``TooSimilar``.
- ``unrelated``: a question on another concept of the course. Must stay below ``Similar``.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from examgen.tools.novelty import cosine_similarity

Embed = Callable[[list[str]], list[list[float]]]
Label = Literal["paraphrase", "related", "unrelated"]
LABELS: tuple[str, ...] = ("paraphrase", "related", "unrelated")
DEFAULT_SIMILAR, DEFAULT_TOO_SIMILAR = 0.80, 0.90


@dataclass(frozen=True)
class NoveltyPair:
    id: str
    label: Label
    source_id: str
    a: str
    b: str


@dataclass(frozen=True)
class PairScore:
    pair: NoveltyPair
    similarity: float


@dataclass(frozen=True)
class Calibration:
    scores: list[PairScore] = field(default_factory=list)
    paraphrase_min: float = 0.0
    unrelated_max: float = 0.0
    separable: bool = False
    similar: float = DEFAULT_SIMILAR
    too_similar: float = DEFAULT_TOO_SIMILAR
    related_max: float | None = None          # None when no pair is labelled "related"


def load_pairs(path: Path) -> list[NoveltyPair]:
    """Load labelled pairs in their original file order."""
    data = json.loads(path.read_text(encoding="utf-8"))
    pairs = []
    for row in data["pairs"]:
        if row["label"] not in LABELS:
            raise ValueError(f"Unknown pair label: {row['label']}")
        pairs.append(NoveltyPair(row["id"], row["label"], row["sourceId"], row["a"], row["b"]))
    return pairs


def _grid(low: float, high: float) -> list[float]:
    """Two-decimal values v with low < v <= high."""
    return [i / 100 for i in range(1, 101) if low < i / 100 <= high + 1e-12]


def calibrate(pairs: Sequence[NoveltyPair], embed: Embed) -> Calibration:
    """Suggest two-decimal thresholds that separate the labels, if possible.

    With paraphrase and unrelated pairs only, both thresholds go through the gap between the two labels. With
    related pairs too, ``too_similar`` must stay above every related and unrelated pair (a new question on the
    same concept is never blocked) and catch at least one paraphrase, and ``similar`` must sit above every
    unrelated pair and at or below every paraphrase. In both cases a default is kept when it fits.
    """
    labels = {pair.label for pair in pairs}
    if not {"paraphrase", "unrelated"} <= labels or not labels <= set(LABELS):
        raise ValueError("Calibration needs at least one paraphrase and one unrelated pair.")
    texts = list(dict.fromkeys(text for pair in pairs for text in (pair.a, pair.b)))
    vectors = dict(zip(texts, embed(texts), strict=True))
    scores = [PairScore(pair, cosine_similarity(vectors[pair.a], vectors[pair.b])) for pair in pairs]
    paraphrase_min = min(s.similarity for s in scores if s.pair.label == "paraphrase")
    unrelated_max = max(s.similarity for s in scores if s.pair.label == "unrelated")
    related = [s.similarity for s in scores if s.pair.label == "related"]
    if related:
        return _calibrate_with_related(scores, paraphrase_min, unrelated_max, max(related))
    valid = [i / 100 for i in range(1, 101)
             if unrelated_max < i / 100 <= paraphrase_min + 1e-12]
    if len(valid) < 2:
        return Calibration(scores, paraphrase_min, unrelated_max)
    # Use defaults when they already fit; otherwise place thresholds through the gap.
    if DEFAULT_SIMILAR in valid and DEFAULT_TOO_SIMILAR in valid:
        similar, too_similar = DEFAULT_SIMILAR, DEFAULT_TOO_SIMILAR
    else:
        similar, too_similar = valid[(len(valid) - 1) // 3], valid[2 * (len(valid) - 1) // 3 + (len(valid) == 2)]
    return Calibration(scores, paraphrase_min, unrelated_max, True, similar, too_similar)


def _calibrate_with_related(scores: list[PairScore], paraphrase_min: float, unrelated_max: float,
                            related_max: float) -> Calibration:
    paraphrase_max = max(s.similarity for s in scores if s.pair.label == "paraphrase")
    too_options = _grid(max(related_max, unrelated_max), paraphrase_max)
    similar_options = _grid(unrelated_max, paraphrase_min)
    if not too_options or not similar_options:
        return Calibration(scores, paraphrase_min, unrelated_max, related_max=related_max)
    too_similar = DEFAULT_TOO_SIMILAR if DEFAULT_TOO_SIMILAR in too_options else too_options[0]
    similar_options = [v for v in similar_options if v < too_similar]
    if not similar_options:
        return Calibration(scores, paraphrase_min, unrelated_max, related_max=related_max)
    similar = DEFAULT_SIMILAR if DEFAULT_SIMILAR in similar_options else similar_options[(len(similar_options) - 1) // 2]
    return Calibration(scores, paraphrase_min, unrelated_max, True, similar, too_similar, related_max)
