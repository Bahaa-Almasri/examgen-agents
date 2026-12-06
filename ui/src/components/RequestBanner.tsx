import { useState } from "react";
import { describeStep } from "../derive";
import { AGENTS, STATUS_COLORS } from "../meta";
import { sourcesText, specChips, type Req } from "../request";
import type { Info, Run, RunEvent, StepEvent, TurnEvent } from "../types";
import { AgentChip } from "./common";

interface Props {
  run: Run;
  info: Info | null;
  events: RunEvent[];
  current: StepEvent | null;
  ended: boolean;
  replaying: boolean;
  onEdit: (request: Req) => void;
}

function Outcome({ run }: { run: Run }) {
  const g = run.generation;
  const pill = <span className="pill" style={{ background: STATUS_COLORS[g.status] }}>{g.status}</span>;
  if (g.status === "Completed" && g.draft) {
    const problems = g.draft.problems.length;
    const questions = g.draft.problems.reduce((n, p) => n + p.questions.length, 0);
    return (
      <div className="rb-outcome">
        {pill}
        <span>
          Draft v{g.draftVersion}: <b>{g.draft.examTitle}</b>, {problems} problem{problems > 1 ? "s" : ""}, {questions} questions
          {g.report ? <>, quality score <b>{g.report.overallScore}</b>{g.report.approved ? " (approved)" : ""}</> : null}. See the Exam draft tab.
        </span>
      </div>
    );
  }
  if (g.status === "NeedsClarification") {
    return <div className="rb-outcome">{pill}<span>Question for the instructor: <b>“{g.clarification?.questions.join(" ") ?? ""}”</b> Answer it on the left.</span></div>;
  }
  if (g.status === "Rejected") {
    return <div className="rb-outcome">{pill}<span>{g.rejection?.reason ?? "The request was rejected."}</span></div>;
  }
  if (g.status === "Failed") {
    const error = g.error as unknown;
    const text = typeof error === "string" ? error : (error as { message?: string } | null)?.message;
    const resumable = !run.recorded && (run.resumeFrom?.length ?? 0) > 0;
    return (
      <div className="rb-outcome">
        {pill}
        <span>{text ?? "The run failed."}{resumable ? " The work done so far is checkpointed: resume it from the left panel." : ""}</span>
      </div>
    );
  }
  return null;
}

export function RequestBanner({ run, info, events, current, ended, replaying, onEdit }: Props) {
  const [compact, setCompact] = useState(false);
  const turns = events.filter((e): e is TurnEvent => e.kind === "turn");
  const first = turns.find((t) => t.input.type === "request");
  if (!first || first.input.type !== "request") return null;
  const request = first.input.request as Req;
  const courseUnits = info?.course?.units ?? [];
  const units: string[] = request.units ?? [];
  const later = turns.filter((t) => t.input.type !== "request");
  const running = run.generation.status === "Running";
  const lastStep = [...events].reverse().find((e): e is StepEvent => e.kind === "step");
  const sideLabel = running ? "Happening now" : replaying ? "Replay: this step"
    : current && lastStep && current.seq !== lastStep.seq ? "Selected step" : "Last step";

  return (
    <div className={`request-banner ${compact ? "compact" : ""}`}>
      <div className="rb-main">
        <div className="rb-label">
          Instructor's request
          <span className="spacer" />
          {!run.recorded && !running && (
            <button className="link" onClick={() => onEdit(request)}>Edit and run again</button>
          )}
          <button className="link" onClick={() => setCompact(!compact)}>{compact ? "Show all" : "Collapse"}</button>
        </div>
        <blockquote className="rb-prompt">
          {request.instructions ? `“${request.instructions}”` : <span className="muted">No free-text instructions.</span>}
        </blockquote>
        {!compact && (
          <>
            <div className="rb-chips">
              {specChips(request).map((c) => <span key={c} className="spec">{c}</span>)}
              {units.length === 0 && <span className="spec unit">units: planner chooses</span>}
              {units.map((u) => (
                <span key={u} className={`spec ${courseUnits.length && !courseUnits.includes(u) ? "unknown" : "unit"}`}
                  title={courseUnits.length && !courseUnits.includes(u) ? "Not a unit of this course" : undefined}>
                  {courseUnits.length && !courseUnits.includes(u) ? "⚠ " : ""}{u}
                </span>
              ))}
              <span className="spec src">sources: {sourcesText(request)}</span>
              {request.reuseMode === "AllowBankReuse" && <span className="spec src">may reuse bank questions</span>}
            </div>
            {later.map((t) => (
              <div key={t.seq} className="rb-turn">
                {t.input.type === "feedback" ? (
                  <><span className="turn-pill">Turn {t.turn}</span> instructor feedback: <b>“{t.input.message}”</b></>
                ) : t.input.type === "resume" ? (
                  <><span className="turn-pill resume">Resume</span> after a failure ({t.input.error ?? "error"}), the run
                    continued from its last checkpoint at <code className="mono">{t.input.next.join(", ")}</code></>
                ) : null}
              </div>
            ))}
            {ended && <Outcome run={run} />}
          </>
        )}
      </div>
      <div className="rb-side">
        <div className="rb-label">{sideLabel}</div>
        {current ? (
          <>
            <div className="rb-step">
              <span className="seq">{current.seq}</span>
              <AgentChip agent={current.agent} compact />
              <code className="mono">{current.node}</code>
              <span className="muted small">turn {current.turn}</span>
            </div>
            <div className="rb-now" style={{ borderColor: AGENTS[current.agent].color }}>{describeStep(current)}</div>
          </>
        ) : (
          <div className="muted small">Starting…</div>
        )}
      </div>
    </div>
  );
}
