"""Deterministic assembly of the contract draft and quality report (plan §11, ``assemble``).

``assemble_draft`` turns the plan and the problem drafts into an ``ExamDraft`` and a ``QualityReport``:

* problems in plan order, numbered and keyed ``p{n}``, questions keyed ``p{n}q{m}`` in slot order;
* marks split to ``totalMarks`` exactly (largest remainder on cents, per question);
* TrueFalse options built canonically, ``correctAnswer = ""`` for Mcq/TrueFalse, FreeForm answer space
  clamped to 3-40 lines;
* markup removed mechanically from every text (the plain-text rule);
* citations resolved from what the tools returned; unknown ids dropped with a warning; a question left
  without a citation gets one by deterministic search, with a Grounding warning;
* reused bank questions copied verbatim from the knowledge base;
* novelty re-checked on the final text; problems still failing review after the last round stay in the
  draft with Warning issues ("downgrade, never drop").

The result is validated against the contract with the request as context. What cannot be fixed
mechanically raises ``AssembleError`` with a message that is safe to show.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import ValidationError

from examgen.config import Settings
from examgen.contract import (
    CHUNK_ID_PATTERN,
    PLACEHOLDER_PATTERN,
    BlueprintAdherence,
    BlueprintCounts,
    ExamDraft,
    GenerationRequest,
    NoveltyVerdict,
    QualityReport,
    QuestionSetKind,
    ReportIssue,
    ReuseMode,
    SourceKind,
    draft_rule_warnings,
    find_markup,
    is_valid_external_id,
    strip_placeholders,
)
from examgen.graph.schemas import (
    Blueprint,
    DraftedQuestion,
    ExamPlan,
    ProblemDraft,
    ReviewReport,
    canonical_unit,
    distribute_marks,
    plan_warnings,
    problem_warnings,
)
from examgen.graph.state import SourceRef
from examgen.ports import StoredQuestion
from examgen.tools.base import NoveltyItem, NoveltyMatch

DEFAULT_ANSWER_SPACE_LINES = 6
_CHUNK_ID_RE = re.compile(CHUNK_ID_PATTERN)


class AssembleError(RuntimeError):
    """The draft cannot be assembled into a valid contract object. The message is safe to show."""


# --------------------------------------------------------------------------------------------------
# Plain text
# --------------------------------------------------------------------------------------------------

_LATEX_WORDS = {
    "leq": "<=", "le": "<=", "geq": ">=", "ge": ">=", "neq": "!=", "ne": "!=", "times": "×", "cdot": "·",
    "div": "÷", "pm": "±", "approx": "≈", "infty": "∞", "rightarrow": "→", "to": "→", "Rightarrow": "⇒",
    "leftarrow": "←", "in": "∈", "notin": "∉", "subset": "⊂", "subseteq": "⊆", "cup": "∪", "cap": "∩",
    "forall": "for all", "exists": "there exists", "land": "AND", "lor": "OR", "neg": "NOT", "dots": "...",
    "ldots": "...", "cdots": "...", "quad": " ", "qquad": " ", "left": "", "right": "", "over": "/",
    "sum": "sum", "prod": "product", "int": "integral", "lim": "lim", "log": "log", "ln": "ln", "sin": "sin",
    "cos": "cos", "tan": "tan", "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "theta": "theta", "lambda": "lambda", "mu": "mu", "sigma": "sigma", "pi": "pi", "omega": "omega",
    "hat": "", "bar": "", "vec": "",
}
_BRACED = r"\{([^{}]*)\}"


def _strip_latex(text: str) -> str:
    text = re.sub(rf"\\d?frac\s*{_BRACED}\s*{_BRACED}", r"(\1)/(\2)", text)
    text = re.sub(rf"\\binom\s*{_BRACED}\s*{_BRACED}", r"C(\1, \2)", text)
    text = re.sub(rf"\\sqrt\s*{_BRACED}", r"sqrt(\1)", text)
    text = re.sub(rf"\\(?:text|textbf|textit|mathrm|mathbf|mathbb|mathcal|emph)\s*{_BRACED}", r"\1", text)
    text = re.sub(rf"\\(?:begin|end)\s*{_BRACED}", "", text)
    text = re.sub(r"\$\$|\\\(|\\\)|\\\[|\\\]", "", text)
    text = re.sub(r"\$(?=\S)([^$\n]*)(?<=\S)\$", r"\1", text)

    def word(match: re.Match[str]) -> str:
        replacement = _LATEX_WORDS.get(match.group(1))
        return match.group(0)[1:] if replacement is None else replacement

    return re.sub(r"\\([A-Za-z]+)", word, text)


def to_plain_text(text: str) -> str:
    """Remove Markdown, HTML and LaTeX markup mechanically, keeping the words."""
    for _ in range(3):
        if not find_markup(text):
            break
        text = re.sub(r"```[A-Za-z0-9_+-]*", "", text)
        text = re.sub(r"`([^`\n]+)`", r"\1", text)
        text = re.sub(r"(?<![\w*])\*\*(?=\S)([^*\n]+)(?<=\S)\*\*(?![\w*])", r"\1", text)
        text = re.sub(r"(?<![\w_])__(?=\S)([^_\n]+)(?<=\S)__(?![\w_])", r"\1", text)
        text = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+", "", text)
        text = re.sub(r"!?\[([^\]\n]+)\]\(([^)\s]+)\)", r"\1 (\2)", text)
        text = re.sub(r"(?m)^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*\|.*$\n?", "", text)
        text = re.sub(r"<br\s*/?>|</p\s*>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"</?[A-Za-z][A-Za-z0-9]*(?:\s+[A-Za-z_:][-\w:.]*\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*/?>", "", text)
        text = html.unescape(text)
        text = _strip_latex(text)
        if PLACEHOLDER_PATTERN.search(text):
            text = strip_placeholders(text)
    if find_markup(text):          # last resort: drop the characters that still form markup
        text = text.replace("`", "'").replace("**", "").replace("__", "").replace("$", "").replace("\\", "")
        text = re.sub(r"[<>]", " ", text) if "HTML tag" in find_markup(text) else text
    return text.strip()


def clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def plain(text: str | None, limit: int) -> str:
    return clip(to_plain_text(text or ""), limit)


# --------------------------------------------------------------------------------------------------
# Inputs and outputs
# --------------------------------------------------------------------------------------------------

NoveltyChecker = Callable[[list[NoveltyItem]], list[NoveltyMatch]]
SourceFinder = Callable[[str, str | None], SourceRef | None]
BankLookup = Callable[[list[str]], dict[str, StoredQuestion]]


@dataclass
class AssembleInputs:
    request: GenerationRequest
    plan: ExamPlan
    drafts: dict[str, ProblemDraft]
    course_units: list[str]
    sources: dict[str, SourceRef]
    settings: Settings
    review: ReviewReport | None = None
    blueprint: Blueprint | None = None
    revision_round: int = 0
    warnings: list[str] = field(default_factory=list)      # runtime warnings of this turn


@dataclass
class Assembled:
    draft: ExamDraft
    report: QualityReport
    warnings: list[str]
    novelty: dict[str, NoveltyMatch]
    new_sources: dict[str, SourceRef]                      # citations found by the fallback search


def novelty_text(question: DraftedQuestion) -> str:
    """The text compared for novelty: the question and its options (not the shared intro)."""
    options = " | ".join(o.text for o in question.options)
    return clip(f"{question.question_text}\n{options}" if options else question.question_text, 8000)


def _citation(ref: SourceRef) -> dict | None:
    if not _CHUNK_ID_RE.match(ref.chunk_id) or not is_valid_external_id(ref.source_id):
        return None
    return {"source_kind": ref.source_kind, "source_id": ref.source_id, "title": clip(ref.title, 200) or ref.source_id,
            "location": clip(ref.location, 100) if ref.location else None, "chunk_id": ref.chunk_id}


def _novelty(match: NoveltyMatch | None) -> dict | None:
    if match is None:
        return None
    closest = {"closest_source_kind": match.closest_source_kind, "closest_source_id": match.closest_source_id,
               "closest_source_title": clip(match.closest_source_title, 200) if match.closest_source_title else None}
    if any(v is None for v in closest.values()) or not is_valid_external_id(match.closest_source_id or ""):
        closest = dict.fromkeys(closest)
    return {"max_similarity": min(1.0, max(0.0, match.max_similarity)), "verdict": match.verdict, **closest}


def _fraction(count: int, total: int) -> float:
    return round(count / total, 2) if total else 0.0


def blueprint_adherence(request: GenerationRequest, blueprint: Blueprint | None,
                        questions: list[dict]) -> BlueprintAdherence:
    counts = blueprint.type_counts() if blueprint is not None else None
    if counts is None and request.question_mix is not None:
        mix = request.question_mix
        counts = {"Mcq": mix.mcq, "TrueFalse": mix.true_false, "FreeForm": mix.free_form}
    fractions = blueprint.difficulty_fractions() if blueprint is not None else None
    if fractions is None and request.difficulty_mix is not None:
        dm = request.difficulty_mix
        fractions = {"Easy": dm.easy, "Medium": dm.medium, "Hard": dm.hard}
    requested = BlueprintCounts(
        mcq=counts["Mcq"] if counts else None, true_false=counts["TrueFalse"] if counts else None,
        free_form=counts["FreeForm"] if counts else None, easy=fractions["Easy"] if fractions else None,
        medium=fractions["Medium"] if fractions else None, hard=fractions["Hard"] if fractions else None)
    types = Counter(str(q["question_type"]) for q in questions)
    levels = Counter(str(q["difficulty"]) for q in questions)
    total = len(questions)
    actual = BlueprintCounts(mcq=types["Mcq"], true_false=types["TrueFalse"], free_form=types["FreeForm"],
                             easy=_fraction(levels["Easy"], total), medium=_fraction(levels["Medium"], total),
                             hard=_fraction(levels["Hard"], total))
    return BlueprintAdherence(requested=requested, actual=actual)


# --------------------------------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------------------------------


def _bank_reuse(question: DraftedQuestion, stored: StoredQuestion | None) -> dict | None:
    """The verbatim fields of a reusable bank question, or None if it cannot be reused as is."""
    if stored is None or stored.set_kind != QuestionSetKind.Bank:
        return None
    bank = stored.question
    if bank.has_figures or str(bank.question_type) != question.question_type or draft_rule_warnings(bank):
        return None
    texts = [bank.question_text, bank.correct_answer or "", bank.answer_format or "",
             *(o.option_text for o in bank.options)]
    if not bank.question_text.strip() or any(find_markup(t) for t in texts):
        return None
    return {"question_text": bank.question_text.strip(),
            "options": [(o.option_text, o.is_correct) for o in sorted(
                bank.options, key=lambda o: o.order_index if o.order_index is not None else 0)],
            "correct_answer": bank.correct_answer or "", "answer_format": bank.answer_format or ""}


def assemble_draft(inputs: AssembleInputs, *, check_novelty: NoveltyChecker | None = None,
                   find_source: SourceFinder | None = None, bank_lookup: BankLookup | None = None) -> Assembled:
    request, plan, settings = inputs.request, inputs.plan, inputs.settings
    warnings: list[str] = list(inputs.warnings)
    issues: list[ReportIssue] = []
    new_sources: dict[str, SourceRef] = {}

    problems = [p for p in plan.problems if p.key in inputs.drafts]
    for missing in [p.key for p in plan.problems if p.key not in inputs.drafts]:
        warnings.append(f"Problem {missing} could not be written and was left out of the draft.")
    if not problems:
        raise AssembleError("No problem could be written for this exam.")
    renumber = {p.key: f"p{n}" for n, p in enumerate(problems, start=1)}

    warnings += plan_warnings(plan, request)
    reuse_allowed = request.reuse_mode == ReuseMode.AllowBankReuse
    reused_ids = [q.source_question_id for p in problems for q in inputs.drafts[p.key].questions
                  if q.source_question_id and reuse_allowed]
    stored = bank_lookup(reused_ids) if (bank_lookup and reused_ids) else {}

    ordered: list[tuple[str, DraftedQuestion]] = []          # (new question key, drafted question)
    for problem in problems:
        draft = inputs.drafts[problem.key]
        warnings += [w.replace(problem.key, renumber[problem.key], 1) for w in problem_warnings(draft)]
        for m, question in enumerate(sorted(draft.questions, key=lambda q: q.slot_index), start=1):
            ordered.append((f"{renumber[problem.key]}q{m}", question))
    weights = distribute_marks([q.marks for _, q in ordered], request.total_marks)
    weight_of = {key: w for (key, _), w in zip(ordered, weights)}

    # novelty on the final text
    novelty: dict[str, NoveltyMatch] = {}
    reuse_text: dict[str, dict] = {}
    for key, question in ordered:
        if question.source_question_id and reuse_allowed:
            verbatim = _bank_reuse(question, stored.get(question.source_question_id))
            if verbatim is None:
                warnings.append(f"{key}: bank question {question.source_question_id} cannot be reused verbatim; "
                                "the author's version is kept as a new question.")
            else:
                reuse_text[key] = verbatim
    if check_novelty is not None:
        items = [NoveltyItem(key=key, text=reuse_text[key]["question_text"] if key in reuse_text
                             else novelty_text(question)) for key, question in ordered]
        try:
            novelty = {m.key: m for m in check_novelty(items)}
        except Exception:  # noqa: BLE001 - a failed check is reported, the draft is still useful
            warnings.append("The final novelty check failed; novelty results are missing from this draft.")

    question_dicts: list[dict] = []
    draft_problems: list[dict] = []
    cursor = 0
    for n, problem in enumerate(problems, start=1):
        pkey = f"p{n}"
        draft = inputs.drafts[problem.key]
        questions: list[dict] = []
        resolved_in_problem: list[SourceRef] = []
        count = len(draft.questions)
        for key, question in ordered[cursor: cursor + count]:
            entry = _question(key, question, problem.unit, inputs, reuse_text.get(key), weight_of[key],
                              novelty.get(key), warnings, issues, resolved_in_problem, find_source, new_sources)
            questions.append(entry)
        cursor += count
        question_dicts += questions
        draft_problems.append({
            "key": pkey, "problem_number": n, "problem_label": f"Problem {n}",
            "problem_intro": plain(draft.problem_intro, 8000),
            "estimated_minutes": min(600, sum(q["estimated_minutes"] for q in questions)),
            "questions": questions})

    issues += _novelty_issues(ordered, novelty, reuse_text, settings)
    review_issues, unresolved = _review_issues(inputs.review, renumber, inputs.revision_round,
                                               {q["key"] for q in question_dicts})
    issues = review_issues + issues
    approved = (inputs.review is not None and inputs.review.approved and not unresolved
                and not any(i.category == "Novelty" and i.severity != "Info" for i in issues))
    if inputs.review is None:
        issues.insert(0, ReportIssue(severity="Warning", category="Accuracy",
                                     message="The quality review could not be completed; review every question."))

    title = request.exam_title or plain(plan.exam_title, 200) or f"{request.exam_type.value} exam"
    draft_dict = {
        "exam_title": plain(title, 200), "exam_type": request.exam_type, "duration_minutes": request.duration_minutes,
        "total_marks": request.total_marks,
        "student_instructions": plain(plan.student_instructions, 4000) or None,
        "problems": draft_problems, "warnings": list(dict.fromkeys(w for w in warnings if w)),
    }
    bank_questions = {qid: s.question.question_text.strip() for qid, s in stored.items()
                      if s.set_kind == QuestionSetKind.Bank}
    known = set(inputs.sources) | set(new_sources)
    try:
        exam = ExamDraft.model_validate(draft_dict, context={"request": request, "bank_questions": bank_questions,
                                                             "known_chunk_ids": known})
    except ValidationError as exc:
        details = "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())
        raise AssembleError(f"The draft failed contract validation: {details}"[:2000]) from exc

    report = QualityReport(
        approved=approved,
        overall_score=inputs.review.overall_score if inputs.review is not None else 0,
        revision_rounds=inputs.revision_round,
        blueprint_adherence=blueprint_adherence(request, inputs.blueprint, question_dicts),
        issues=issues)
    return Assembled(draft=exam, report=report, warnings=exam.warnings, novelty=novelty, new_sources=new_sources)


def _question(key: str, question: DraftedQuestion, problem_unit: str, inputs: AssembleInputs,
              verbatim: dict | None, weight: float, match: NoveltyMatch | None, warnings: list[str],
              issues: list[ReportIssue], resolved_in_problem: list[SourceRef], find_source: SourceFinder | None,
              new_sources: dict[str, SourceRef]) -> dict:
    qtype = question.question_type
    text = verbatim["question_text"] if verbatim else plain(question.question_text, 4000)
    if verbatim:
        option_pairs = verbatim["options"]
        model_answer, rubric = verbatim["correct_answer"], verbatim["answer_format"]
    else:
        option_pairs = [(plain(o.text, 1000), o.is_correct) for o in question.options]
        model_answer, rubric = question.correct_answer, question.answer_format
    entry: dict = {
        "key": key, "question_text": text, "question_type": qtype,
        "unit": clip(canonical_unit(question.unit, inputs.course_units) or problem_unit or question.unit, 100),
        "difficulty": question.difficulty, "bloom_level": question.bloom_level, "grade_weight": weight,
        "estimated_minutes": max(0, min(600, question.estimated_minutes)),
        "rationale": plain(question.rationale, 2000) or None,
        "source_question_id": question.source_question_id if verbatim else None,
        "novelty": _novelty(match),
    }
    if qtype == "TrueFalse":
        true_correct = any(t.strip().casefold() == "true" and c for t, c in option_pairs)
        entry["options"] = [{"option_text": "True", "is_correct": true_correct, "order_index": 0},
                            {"option_text": "False", "is_correct": not true_correct, "order_index": 1}]
        entry.update(correct_answer="", answer_format=None, free_form_options=None)
    elif qtype == "Mcq":
        entry["options"] = [{"option_text": t, "is_correct": c, "order_index": i} for i, (t, c) in enumerate(option_pairs)]
        entry.update(correct_answer="", answer_format=None, free_form_options=None)
    else:
        lines = question.answer_space_lines or DEFAULT_ANSWER_SPACE_LINES
        entry.update(options=[], correct_answer=plain(model_answer, 2000), answer_format=plain(rubric, 4000),
                     free_form_options={"answer_space_lines": max(3, min(40, lines))})

    citations, dropped = [], []
    for chunk_id in dict.fromkeys(question.citation_chunk_ids):
        ref = inputs.sources.get(chunk_id)
        citation = _citation(ref) if ref is not None else None
        if citation is None:
            dropped.append(chunk_id)
        else:
            citations.append(citation)
            resolved_in_problem.append(ref)
    if dropped:
        warnings.append(f"{key}: dropped citation id(s) not returned by any tool: {', '.join(dropped)}.")
    if not citations and entry["source_question_id"] is None:
        ref = _fallback_source(text, entry["unit"], inputs, resolved_in_problem, find_source)
        citation = _citation(ref) if ref is not None else None
        if citation is None:
            raise AssembleError(f"Question {key} could not be grounded in the course material.")
        citations.append(citation)
        if ref.chunk_id not in inputs.sources:
            new_sources[ref.chunk_id] = ref
        issues.append(ReportIssue(
            problem_key=key.split("q")[0], question_key=key, severity="Warning", category="Grounding",
            message=f"{key} cited no source found in this run; {ref.chunk_id} ({clip(ref.title, 80)}) was attached "
                    "by search. Check that it supports the question."))
    entry["citations"] = citations
    return entry


def _fallback_source(text: str, unit: str, inputs: AssembleInputs, in_problem: list[SourceRef],
                     find_source: SourceFinder | None) -> SourceRef | None:
    """Deterministic fallback: a source of the same problem, then a lecture of the same unit, then search."""
    lectures = [r for r in in_problem if r.source_kind == SourceKind.Lecture]
    if lectures:
        return lectures[0]
    same_unit = sorted((r for r in inputs.sources.values()
                        if r.source_kind == SourceKind.Lecture and r.unit and r.unit.casefold() == unit.casefold()),
                       key=lambda r: r.chunk_id)
    if same_unit:
        return same_unit[0]
    if find_source is not None:
        try:
            return find_source(text, unit)
        except Exception:  # noqa: BLE001 - no fallback citation; the caller fails the question
            return None
    return None


def _novelty_issues(ordered: list[tuple[str, DraftedQuestion]], novelty: dict[str, NoveltyMatch],
                    reuse_text: dict[str, dict], settings: Settings) -> list[ReportIssue]:
    issues: list[ReportIssue] = []
    reported_pairs: set[frozenset[str]] = set()
    for key, question in ordered:
        match = novelty.get(key)
        if match is None:
            continue
        pkey = key.split("q")[0]
        reused_itself = key in reuse_text and match.closest_source_id == question.source_question_id
        if match.verdict == NoveltyVerdict.TooSimilar and not reused_itself:
            issues.append(ReportIssue(
                problem_key=pkey, question_key=key, severity="Warning", category="Novelty",
                message=f"{key} is very similar ({match.max_similarity:.2f}) to {match.closest_source_kind or 'a'} "
                        f"question {match.closest_source_id or ''} ({clip(match.closest_source_title or '', 80)})."))
        elif match.verdict == NoveltyVerdict.Similar and not reused_itself:
            issues.append(ReportIssue(
                problem_key=pkey, question_key=key, severity="Info", category="Novelty",
                message=f"{key} resembles {match.closest_source_kind} question {match.closest_source_id} "
                        f"(similarity {match.max_similarity:.2f})."))
        if match.duplicate_of and (match.duplicate_similarity or 0) >= settings.novelty_too_similar:
            pair = frozenset((key, match.duplicate_of))
            if pair in reported_pairs:
                continue
            reported_pairs.add(pair)
            issues.append(ReportIssue(
                problem_key=pkey, question_key=key, severity="Warning", category="Novelty",
                message=f"{key} nearly duplicates {match.duplicate_of} "
                        f"(similarity {match.duplicate_similarity:.2f})."))
    return issues


def _review_issues(review: ReviewReport | None, renumber: dict[str, str], rounds: int,
                   question_keys: set[str]) -> tuple[list[ReportIssue], list[str]]:
    """Review issues in report form. Errors left on problems still marked revise become Warnings."""
    if review is None:
        return [], []
    issues: list[ReportIssue] = []
    unresolved: list[str] = []
    for problem in review.problems:
        if problem.problem_key not in renumber:
            continue
        pkey = renumber[problem.problem_key]
        if problem.verdict == "revise":
            unresolved.append(pkey)
        for found in problem.issues:
            qkey = None
            if found.question_key:
                candidate = pkey + found.question_key[len(problem.problem_key):] \
                    if found.question_key.startswith(problem.problem_key + "q") else found.question_key
                qkey = candidate if candidate in question_keys else None
            severity, message = found.severity, found.message
            if severity == "Error":
                severity = "Warning"
                message = f"Unresolved after {rounds} revision round(s): {message}"
            if found.suggested_fix:
                message = f"{message} Suggested fix: {found.suggested_fix}"
            issues.append(ReportIssue(problem_key=pkey, question_key=qkey, severity=severity,
                                      category=found.category, message=clip(message, 2000)))
    return issues, unresolved
