import { useState } from "react";
import type { ExamDraft, Generation, QualityReport } from "../types";
import { Empty, Mono } from "./common";

interface Props {
  draft: ExamDraft | null;
  report: QualityReport | null;
  generation: Generation | null;
  ended: boolean;
}

export function ExamTab({ draft, report, generation, ended }: Props) {
  const [answers, setAnswers] = useState(true);
  const status = ended ? generation?.status : "Running";

  if (!draft) {
    if (ended && generation?.clarification) {
      return (
        <div className="outcome warn">
          <h2>Needs clarification</h2>
          <ul>{generation.clarification.questions.map((q) => <li key={q}>{q}</li>)}</ul>
          <p className="muted">Answer in the feedback box: the same thread continues from its checkpoint.</p>
        </div>
      );
    }
    if (ended && generation?.rejection) {
      return (
        <div className="outcome bad">
          <h2>Rejected</h2>
          <p>{generation.rejection.reason}</p>
        </div>
      );
    }
    if (ended && generation?.error) {
      return (
        <div className="outcome bad">
          <h2>Failed</h2>
          <p>{generation.error}</p>
        </div>
      );
    }
    return <Empty>{status === "Running" ? "The exam appears here when the graph reaches assemble." : "No draft yet."}</Empty>;
  }

  return (
    <div className="exam-layout">
      <div className="paper">
        <div className="paper-head">
          <div className="draft-flag">DRAFT · for instructor review</div>
          <h1>{draft.examTitle}</h1>
          <div className="paper-meta">
            {draft.examType} · {draft.durationMinutes} minutes · {draft.totalMarks} marks
          </div>
          {draft.studentInstructions && <p className="instructions">{draft.studentInstructions}</p>}
          <label className="toggle">
            <input type="checkbox" checked={answers} onChange={(e) => setAnswers(e.target.checked)} /> show answer key
          </label>
        </div>
        {draft.problems.map((problem) => (
          <div key={problem.key} className="problem">
            <h2>
              {problem.problemNumber}. {problem.problemLabel}
            </h2>
            {problem.problemIntro && <p className="intro">{problem.problemIntro}</p>}
            {problem.questions.map((q) => (
              <div key={q.key} className="question">
                <div className="q-head">
                  <Mono>{q.key}</Mono>
                  <span className="slot">{q.questionType}</span>
                  <span className="slot">{q.difficulty}</span>
                  <span className="slot">{q.bloomLevel}</span>
                  <span className="marks">{q.gradeWeight} marks</span>
                </div>
                <p className="q-text">{q.questionText}</p>
                {q.options.length > 0 && (
                  <ol className="options" type="a">
                    {[...q.options].sort((a, b) => a.orderIndex - b.orderIndex).map((o) => (
                      <li key={o.orderIndex} className={answers && o.isCorrect ? "correct" : ""}>{o.optionText}</li>
                    ))}
                  </ol>
                )}
                {answers && q.questionType === "FreeForm" && (
                  <div className="answer">
                    <b>Model answer:</b> {q.correctAnswer}
                    {q.answerFormat && <div><b>Rubric:</b> {q.answerFormat}</div>}
                  </div>
                )}
                <div className="q-foot">
                  {q.citations.map((c) => (
                    <span key={c.chunkId} className="cite" title={c.title}>source {c.chunkId}</span>
                  ))}
                  {q.novelty && (
                    <span className={`verdict v-${q.novelty.verdict}`}>
                      novelty {q.novelty.verdict} · {q.novelty.maxSimilarity.toFixed(2)}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        ))}
        {draft.warnings.length > 0 && (
          <div className="warnings">{draft.warnings.map((w) => <p key={w}>⚠ {w}</p>)}</div>
        )}
      </div>
      {report && (
        <aside className="report">
          <h3>Quality report</h3>
          <div className="score-big">{report.overallScore}</div>
          <p>{report.approved ? "Approved by the Quality Reviewer" : "Not fully approved"} · {report.revisionRounds} revision round{report.revisionRounds === 1 ? "" : "s"}</p>
          {report.issues.length > 0 && (
            <ul>
              {report.issues.map((i, n) => (
                <li key={n}><span className={`sev sev-${i.severity}`}>{i.severity}</span> {i.questionKey ?? i.problemKey}: {i.message}</li>
              ))}
            </ul>
          )}
        </aside>
      )}
    </div>
  );
}
