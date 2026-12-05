"""Custom tool ``course_catalog``: what the course covers, per unit, and its past exams.

"""

from __future__ import annotations

from langchain_core.tools import BaseTool
from langchain_core.tools import StructuredTool

from examgen.contract import Difficulty, QuestionSetKind, QuestionType
from examgen.ports import CourseNotFound
from examgen.tools.base import (
    MAX_TOOL_OUTPUT_CHARS,
    TOOL_COURSE_CATALOG,
    CourseCatalog,
    PastExamInfo,
    UnitCoverage,
    to_tool_json,
)
from examgen.tools.base import ToolContext


def make_course_catalog(ctx: ToolContext) -> BaseTool:
    """Build a tool that summarizes indexed material for the entire course."""
    def catalog() -> str:
        course = ctx.kb.get_course(ctx.course_id)
        summary = ctx.kb.course_summary(ctx.course_id)
        if course is None or summary is None:
            raise CourseNotFound(ctx.course_id)

        documents = ctx.kb.list_documents(ctx.course_id)
        sets = ctx.kb.list_question_sets(ctx.course_id)
        questions = ctx.kb.list_questions(ctx.course_id)
        unit_rows = []
        for unit in course.units:
            unit_docs = [doc for doc in documents if doc.unit == unit]
            unit_bank = [item.question for item in questions
                         if item.set_kind == QuestionSetKind.Bank and item.question.unit == unit]
            unit_exams = [item.question for item in questions
                          if item.set_kind == QuestionSetKind.PastExam and item.question.unit == unit]
            type_counts = {kind.value: sum(q.question_type == kind for q in unit_bank) for kind in QuestionType}
            difficulty_counts = {level.value: sum(q.difficulty == level for q in unit_bank)
                                 for level in Difficulty
                                 if any(q.difficulty == level for q in unit_bank)}
            unit_rows.append(UnitCoverage(
                unit=unit,
                lecture_chunks=sum(doc.chunk_count for doc in unit_docs),
                bank_questions=len(unit_bank),
                bank_by_type=type_counts,
                bank_by_difficulty=difficulty_counts,
                past_exam_questions=len(unit_exams),
            ))

        past_exams = []
        for item in sets:
            if item.kind != QuestionSetKind.PastExam:
                continue
            exam_questions = [q for q in questions if q.set_id == item.external_id]
            past_exams.append(PastExamInfo(
                set_id=item.external_id, title=item.title, exam_type=item.exam_type, held_on=item.held_on,
                question_count=item.question_count,
                units=sorted({q.question.unit for q in exam_questions if q.question.unit}),
            ))
        result = CourseCatalog(
            course_code=course.course_code, course_title=course.course_title,
            document_count=summary.document_count, lecture_chunk_count=summary.lecture_chunk_count,
            bank_question_count=summary.bank_question_count,
            past_exam_question_count=summary.past_exam_question_count,
            units=unit_rows, past_exams=past_exams,
        )
        return to_tool_json(result, max_chars=MAX_TOOL_OUTPUT_CHARS)

    return StructuredTool.from_function(
        catalog, name=TOOL_COURSE_CATALOG,
        description="Summarize this course's coverage, indexed documents, question banks, and past exams.")
