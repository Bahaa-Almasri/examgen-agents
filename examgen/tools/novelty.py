"""Compare draft questions against the course and check for exam-level duplicates."""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Annotated

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field

from examgen.contract import SourceKind
from examgen.ports import source_question_text
from examgen.tools.base import (
    TOOL_CHECK_NOVELTY, NoveltyItem, NoveltyMatch, ToolContext,
    novelty_verdict, to_tool_json, truncate,
)


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Return cosine similarity, clamped to the contract's [0, 1] range."""
    norm = math.sqrt(math.fsum(x * x for x in left) * math.fsum(y * y for y in right))
    if not norm:
        return 0.0
    return max(0.0, min(1.0, math.fsum(x * y for x, y in zip(left, right, strict=True)) / norm))


def make_check_novelty(ctx: ToolContext) -> BaseTool:
    """Build a course-scoped novelty tool using symmetric document embeddings."""

    def check_novelty(items: Annotated[list[NoveltyItem], Field(min_length=1, max_length=40)]) -> str:
        """Compare draft questions with course questions and identify duplicate exam questions."""
        stored = ctx.kb.list_questions(ctx.course_id)
        stored_texts = [source_question_text(entry.question) for entry in stored]
        prior_texts = [source_question_text(question) for question in ctx.already_on_exam]
        item_texts = [item.text for item in items]
        texts = list(dict.fromkeys(stored_texts + prior_texts + item_texts))
        vectors = dict(zip(texts, ctx.kb.embed_texts(texts), strict=True))

        def score(a: str, b: str) -> float:
            return cosine_similarity(vectors[a], vectors[b])

        results: list[NoveltyMatch] = []
        for i, item in enumerate(items):
            similarity = 0.0
            closest = {}
            if stored:
                # Prefer an exact textual match when two vector scores tie.
                index = max(range(len(stored)), key=lambda j: (
                    score(item.text, stored_texts[j]), item.text == stored_texts[j]))
                entry = stored[index]
                similarity = score(item.text, stored_texts[index])
                closest = {
                    "closest_source_kind": SourceKind(entry.set_kind.value),
                    "closest_source_id": entry.question.external_id,
                    "closest_source_title": entry.set_title,
                    "closest_text": truncate(stored_texts[index]),
                }

            candidates = [(other.key, other.text) for j, other in enumerate(items) if j != i]
            candidates += [(f"alreadyOnExam[{j}]", value) for j, value in enumerate(prior_texts)]
            duplicate = {}
            if candidates:
                name, value = max(candidates, key=lambda pair: score(item.text, pair[1]))
                duplicate_score = score(item.text, value)
                if duplicate_score >= ctx.settings.novelty_similar:
                    duplicate = {"duplicate_of": name, "duplicate_similarity": duplicate_score}

            results.append(NoveltyMatch(
                key=item.key, max_similarity=similarity, verdict=novelty_verdict(similarity, ctx.settings),
                **closest, **duplicate,
            ))

        # Never discard a result just to satisfy the generic tool output limit.
        return to_tool_json(results, max_chars=1_000_000)

    return StructuredTool.from_function(check_novelty, name=TOOL_CHECK_NOVELTY)
