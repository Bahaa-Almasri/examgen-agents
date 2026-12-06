import { useEffect, useState } from "react";
import { STATUS_COLORS } from "../meta";
import type { Req } from "../request";
import type { Info, Run, RunSummary, Scenario } from "../types";
import { Mono } from "./common";

interface Props {
  info: Info | null;
  scenarios: Scenario[];
  runs: RunSummary[];
  run: Run | null;
  busy: boolean;
  onCompose: (scenario: Scenario | null) => void;
  onOpen: (id: string) => void;
  onFeedback: (message: string) => void;
  onResume: () => void;
  onIngest: () => void;
}

function CourseCard({ info, busy, onIngest }: { info: Info | null; busy: boolean; onIngest: () => void }) {
  if (!info) return <div className="card muted">Loading…</div>;
  const c = info.course;
  return (
    <div className="card course">
      {c ? (
        <>
          <div className="course-title"><span className="course-code">{c.courseCode}</span> {c.courseTitle}</div>
          <div className="muted small">
            {c.documentCount} lectures · {c.bankQuestionCount + c.pastExamQuestionCount} bank and past-exam questions, indexed for vector search
          </div>
        </>
      ) : (
        <>
          <div className="course-title">Sample course not indexed</div>
          <p className="muted small">Index the synthetic DB101 course (lectures, question bank, past exams) into Chroma.</p>
          <button className="primary" onClick={onIngest} disabled={busy}>{busy ? "Indexing…" : "Ingest sample course"}</button>
        </>
      )}
      {!info.llmReady && <div className="warn-box small">Set LLM_MODEL and GOOGLE_API_KEY in .env to run the LLM scenarios.</div>}
    </div>
  );
}

function ScenarioItem({ scenario, disabled, onCompose }: { scenario: Scenario; disabled: boolean; onCompose: () => void }) {
  const request = scenario.request as Req;
  return (
    <button className="scenario-item" onClick={onCompose} disabled={disabled}>
      <span className="scenario-title">
        {scenario.title}
        {!scenario.llm && <span className="tag free">no model call</span>}
      </span>
      <span className="scenario-prompt">“{String(request.instructions ?? "")}”</span>
    </button>
  );
}

function FeedbackBox({ run, suggestions, busy, onSend }: { run: Run; suggestions: string[]; busy: boolean; onSend: (m: string) => void }) {
  const [text, setText] = useState("");
  const g = run.generation;
  useEffect(() => setText(""), [run.generationId, g.turn]);
  const clarifying = g.status === "NeedsClarification";
  return (
    <div className="card feedback">
      <div className="scenario-title">{clarifying ? "Answer the clarifying question" : "Send feedback on the draft"}</div>
      {clarifying && g.clarification && (
        <ul className="small">{g.clarification.questions.map((q) => <li key={q}>{q}</li>)}</ul>
      )}
      <p className="muted small">Continues the same thread (turn {g.turn} → {g.turn + 1}) from its last checkpoint.</p>
      {suggestions.map((s) => (
        <button key={s} className="chip-button block" onClick={() => setText(s)}>{s}</button>
      ))}
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Type feedback…" />
      <button className="primary" disabled={busy || !text.trim()} onClick={() => onSend(text.trim())}>Send feedback</button>
    </div>
  );
}

function ResumeBox({ run, busy, onResume }: { run: Run; busy: boolean; onResume: () => void }) {
  const next = run.resumeFrom ?? [];
  return (
    <div className="card resume-box">
      <div className="scenario-title">The run failed</div>
      <p className="small">{run.generation.error ?? "The generation failed."}</p>
      <p className="muted small">
        LangGraph saved a checkpoint after every finished step. Resuming runs <Mono>{next.join(", ")}</Mono> again
        and continues from there: the work already done is kept.
      </p>
      <button className="primary" disabled={busy} onClick={onResume}>Resume from the last checkpoint ▶</button>
    </div>
  );
}

export function Sidebar({ info, scenarios, runs, run, busy, onCompose, onOpen, onFeedback, onResume, onIngest }: Props) {
  const running = run?.generation.status === "Running";
  const canFeedback = run && !run.recorded && ["Completed", "NeedsClarification"].includes(run.generation.status);
  const scenario = scenarios.find((s) => s.id === run?.scenarioId);
  const [showAll, setShowAll] = useState(false);
  return (
    <aside className="sidebar">
      <CourseCard info={info} busy={busy} onIngest={onIngest} />
      {canFeedback && run && (
        <FeedbackBox run={run} suggestions={scenario?.feedback ?? []} busy={busy} onSend={onFeedback} />
      )}
      {run && !run.recorded && run.generation.status === "Failed" && (run.resumeFrom?.length ?? 0) > 0 && (
        <ResumeBox run={run} busy={busy} onResume={onResume} />
      )}
      <h4>Example exam requests</h4>
      <div className="scenario-list">
        {scenarios.map((s) => (
          <ScenarioItem key={s.id} scenario={s} disabled={busy || running || !info?.course || (s.llm && !info?.llmReady)}
            onCompose={() => onCompose(s)} />
        ))}
      </div>
      <button className="chip-button block compose-own" disabled={busy || running || !info?.course} onClick={() => onCompose(null)}>
        ✎ Write your own request
      </button>
      <h4>Previous runs</h4>
      <div className="runs">
        {runs.length === 0 && <div className="muted small">No runs yet.</div>}
        {runs.slice(0, showAll ? runs.length : 5).map((r) => (
          <button key={r.generationId} className={`run-item ${r.generationId === run?.generationId ? "selected" : ""}`}
            onClick={() => onOpen(r.generationId)}>
            <span className="run-status" style={{ background: STATUS_COLORS[r.status] }} />
            <span className="run-title">{r.title}</span>
            <span className="muted small">{r.recorded ? "saved" : `turn ${r.turn}`}</span>
          </button>
        ))}
        {runs.length > 5 && (
          <button className="link" onClick={() => setShowAll(!showAll)}>{showAll ? "Show fewer" : `Show all ${runs.length}`}</button>
        )}
      </div>
    </aside>
  );
}
