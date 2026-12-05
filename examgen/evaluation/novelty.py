"""Evaluate semantic similarity on labelled question pairs and recommend thresholds."""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from examgen.tools.novelty import cosine_similarity

Embed = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class NoveltyPair:
    id: str
    label: Literal["paraphrase", "unrelated"]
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
    similar: float = 0.80
    too_similar: float = 0.90


def load_pairs(path: Path) -> list[NoveltyPair]:
    """Load labelled pairs in their original file order."""
    data = json.loads(path.read_text(encoding="utf-8"))
    pairs = []
    for row in data["pairs"]:
        if row["label"] not in ("paraphrase", "unrelated"):
            raise ValueError(f"Unknown pair label: {row['label']}")
        pairs.append(NoveltyPair(row["id"], row["label"], row["sourceId"], row["a"], row["b"]))
    return pairs


def calibrate(pairs: Sequence[NoveltyPair], embed: Embed) -> Calibration:
    """Suggest two-decimal thresholds that separate the labels, if possible."""
    if {pair.label for pair in pairs} != {"paraphrase", "unrelated"}:
        raise ValueError("Calibration needs at least one paraphrase and one unrelated pair.")
    texts = list(dict.fromkeys(text for pair in pairs for text in (pair.a, pair.b)))
    vectors = dict(zip(texts, embed(texts), strict=True))
    scores = [PairScore(pair, cosine_similarity(vectors[pair.a], vectors[pair.b])) for pair in pairs]
    paraphrase_min = min(s.similarity for s in scores if s.pair.label == "paraphrase")
    unrelated_max = max(s.similarity for s in scores if s.pair.label == "unrelated")
    valid = [i / 100 for i in range(1, 101)
             if unrelated_max < i / 100 <= paraphrase_min + 1e-12]
    if len(valid) < 2:
        return Calibration(scores, paraphrase_min, unrelated_max)
    # Use defaults when they already fit; otherwise place thresholds through the gap.
    if 0.80 in valid and 0.90 in valid:
        similar, too_similar = 0.80, 0.90
    else:
        similar, too_similar = valid[(len(valid) - 1) // 3], valid[2 * (len(valid) - 1) // 3 + (len(valid) == 2)]
    return Calibration(scores, paraphrase_min, unrelated_max, True, similar, too_similar)
