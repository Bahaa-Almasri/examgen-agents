"""Custom tool ``check_novelty``: how close draft questions are to existing ones.

Status: interface only. To be implemented by the novelty & demo workstream.
"""

from __future__ import annotations

from langchain_core.tools import BaseTool

from examgen.tools.base import ToolContext


def make_check_novelty(ctx: ToolContext) -> BaseTool:
    """Build the ``check_novelty`` tool for one generation.

    Contract:
    - Name ``check_novelty`` (``TOOL_CHECK_NOVELTY``). Args: ``items: list[NoveltyItem]`` (1-40).
    - Compares each item's text (embedded the same way as indexed questions) against:
      every Bank and PastExam question of ``ctx.course_id`` (always, whatever ``ctx.sources`` says),
      ``ctx.already_on_exam``, and the other items in the same call (intra-exam duplicates).
    - Returns ``to_tool_json(list[NoveltyMatch])``, one per item, in input order. ``maxSimilarity`` and
      ``verdict`` (via ``novelty_verdict``) describe the closest Bank/PastExam question; near-duplicates
      among the other items or ``alreadyOnExam`` go in ``duplicateOf`` / ``duplicateSimilarity``.
    - Compares texts after ``contract.strip_placeholders`` (stored questions and ``alreadyOnExam`` alike), so
      ``[[name:value]]`` placeholders do not distort the similarity.
    """
    raise NotImplementedError("check_novelty is not implemented yet (novelty & demo workstream)")
