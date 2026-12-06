import { useMemo, useState } from "react";
import { structuredRecords, type StructuredRecord } from "../derive";
import type { SchemaInfo, StepEvent } from "../types";
import { AgentChip, Empty, JsonView, Mono, Section } from "./common";

const list = (items: unknown) => (Array.isArray(items) && items.length ? items.join(", ") : "—");

function Summary({ record }: { record: StructuredRecord }) {
  const d = record.data;
  switch (record.schema) {
    case "IntakeResult":
      return (
        <div className="summary">
          <div className="big-field">decision: <span className={`decision d-${d.decision}`}>{d.decision}</span></div>
          {d.blueprint && (
            <table className="kv">
              <tbody>
                <tr><th>units</th><td>{list(d.blueprint.units)}</td></tr>
                <tr><th>problem_count</th><td>{d.blueprint.problem_count ?? "—"}</td></tr>
                <tr><th>mcq / true_false / free_form</th><td>{d.blueprint.mcq_count ?? "—"} / {d.blueprint.true_false_count ?? "—"} / {d.blueprint.free_form_count ?? "—"}</td></tr>
                <tr><th>emphasis</th><td>{list(d.blueprint.emphasis)}</td></tr>
              </tbody>
            </table>
          )}
          {d.clarifying_questions?.length > 0 && <ul>{d.clarifying_questions.map((q: string) => <li key={q}>{q}</li>)}</ul>}
          {d.rejection_reason && <p><b>rejection_reason:</b> {d.rejection_reason}</p>}
          {d.safety_notes?.length > 0 && <p><b>safety_notes:</b> {list(d.safety_notes)}</p>}
        </div>
      );
    case "FeedbackPlan":
      return (
        <div className="summary">
          <div className="big-field">action: <span className={`decision d-${d.action}`}>{d.action}</span></div>
          <p><b>target_problem_keys:</b> {list(d.target_problem_keys)}</p>
          {d.change_requests?.map((c: { problem_key: string; instruction: string }) => (
            <p key={c.problem_key}><Mono>{c.problem_key}</Mono> {c.instruction}</p>
          ))}
          {d.global_instruction && <p><b>global_instruction:</b> {d.global_instruction}</p>}
        </div>
      );
    case "ExamPlan":
      return (
        <div className="summary">
          <div className="big-field">{d.exam_title}</div>
          {d.rationale && <p className="muted">{d.rationale}</p>}
          <table className="grid-table">
            <thead><tr><th>key</th><th>title</th><th>unit</th><th>question slots</th></tr></thead>
            <tbody>
              {d.problems.map((p: any) => (
                <tr key={p.key}>
                  <td><Mono>{p.key}</Mono></td>
                  <td>{p.title}</td>
                  <td>{p.unit}</td>
                  <td>
                    {p.question_slots.map((s: any, i: number) => (
                      <span key={i} className="slot">{s.question_type} · {s.difficulty} · {s.marks} marks</span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "ProblemDraft":
      return (
        <div className="summary">
          {d.problem_intro && <p className="intro">{d.problem_intro}</p>}
          {d.questions.map((q: any, i: number) => (
            <div key={i} className="q-mini">
              <span className="slot">{q.question_type} · {q.difficulty} · {q.marks} marks</span> {q.question_text}
              {q.options?.length > 0 && (
                <ul className="options">
                  {q.options.map((o: any, j: number) => <li key={j} className={o.is_correct ? "correct" : ""}>{o.text}</li>)}
                </ul>
              )}
              {q.citation_chunk_ids?.length > 0 && <div className="muted small">cites {list(q.citation_chunk_ids)}</div>}
            </div>
          ))}
        </div>
      );
    case "ReviewReport":
      return (
        <div className="summary">
          <div className="big-field">
            approved: <span className={`decision d-${d.approved ? "proceed" : "revise"}`}>{String(d.approved)}</span>
            <span className="score">score {d.overall_score}</span>
          </div>
          {d.problems.map((p: any) => (
            <div key={p.problem_key} className="review-problem">
              <Mono>{p.problem_key}</Mono> <span className={`verdict v-${p.verdict}`}>{p.verdict}</span>
              <ul>
                {p.issues.map((issue: any, i: number) => (
                  <li key={i}><span className={`sev sev-${issue.severity}`}>{issue.severity}</span> {issue.category}: {issue.message}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      );
    case "QualityReport":
      return (
        <div className="summary">
          <div className="big-field">approved: {String(d.approved)} <span className="score">score {d.overallScore}</span></div>
          <p>revision rounds: {d.revisionRounds}</p>
        </div>
      );
    case "ExamDraft":
      return (
        <div className="summary">
          <div className="big-field">{d.examTitle}</div>
          <p>{d.problems.length} problems · {d.totalMarks} marks · {d.durationMinutes} min. Rendered in the Exam draft tab.</p>
        </div>
      );
    default:
      return null;
  }
}

export function StructuredTab({ steps, schemas }: { steps: StepEvent[]; schemas: Record<string, SchemaInfo> }) {
  const records = useMemo(() => structuredRecords(steps), [steps]);
  const [picked, setPicked] = useState(-1);
  const [mode, setMode] = useState<"view" | "json" | "schema">("view");
  const record = records[picked] ?? records[records.length - 1];
  const schema = record ? schemas[record.schema] : undefined;

  if (!records.length) return <Empty>No structured outputs yet.</Empty>;
  return (
    <div className="structured-layout">
      <div className="pane">
        <div className="pane-title">Structured outputs, in order</div>
        {records.map((r, i) => (
          <button key={`${r.seq}-${r.schema}-${r.key}`} className={`structured-item ${r === record ? "selected" : ""}`} onClick={() => setPicked(i)}>
            <span className="seq">{r.seq}</span>
            <span className="s-name"><Mono>{r.schema}</Mono>{r.key ? ` ${r.key}` : ""}</span>
            <AgentChip agent={r.agent} compact />
          </button>
        ))}
      </div>
      <div className="pane">
        {record && (
          <>
            <div className="detail-head">
              <h2><Mono>{record.schema}</Mono>{record.key ? ` · ${record.key}` : ""}</h2>
              <AgentChip agent={record.agent} />
              <span className="muted">step {record.seq} · <Mono>{record.node}</Mono> → state.<Mono>{record.field}</Mono></span>
            </div>
            <p className="muted small">
              {schema
                ? <>The agent answers through <Mono>with_structured_output({record.schema})</Mono>. The reply is validated against the Pydantic model, with the run's context (requested mix, units, the citations its tools really returned); one repair attempt follows if it fails.</>
                : <>Built deterministically from the validated agent outputs, then validated against the HTTP contract.</>}
            </p>
            {schema?.doc && <p className="doc">{schema.doc}</p>}
            <div className="subtabs">
              <button className={mode === "view" ? "on" : ""} onClick={() => setMode("view")}>Summary</button>
              <button className={mode === "json" ? "on" : ""} onClick={() => setMode("json")}>JSON</button>
              {schema && <button className={mode === "schema" ? "on" : ""} onClick={() => setMode("schema")}>JSON Schema</button>}
            </div>
            {mode === "view" && <Summary record={record} />}
            {mode === "json" && <JsonView value={record.data} open={3} />}
            {mode === "schema" && schema && (
              <>
                {schema.wire && (
                  <p className="muted small">
                    Gemini receives a copy of this schema without numeric, length and item-count bounds (it can't compile them);
                    Pydantic still enforces every bound.
                  </p>
                )}
                <Section title="Pydantic JSON Schema">
                  <JsonView value={schema.schema} open={2} />
                </Section>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
