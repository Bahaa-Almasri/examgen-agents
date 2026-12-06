import { useEffect, useState } from "react";
import { EXAM_TYPES, editable, sourcesOf, wireRequest, type Req } from "../request";
import type { Info, Scenario } from "../types";
import { JsonView, Mono } from "./common";

interface Props {
  info: Info | null;
  scenario: Scenario | null;
  initial: Req;
  busy: boolean;
  error: string;
  onGenerate: (request: Req) => void;
  onClose: () => void;
}

const MIX_KEYS: [string, string][] = [["mcq", "MCQ"], ["trueFalse", "True/false"], ["freeForm", "Free-form"]];

function toNumber(value: string): number | undefined {
  return value.trim() === "" ? undefined : Number(value);
}

export function RequestComposer({ info, scenario, initial, busy, error, onGenerate, onClose }: Props) {
  const [req, setReq] = useState<Req>(() => editable(initial));
  const [newUnit, setNewUnit] = useState("");
  const [showJson, setShowJson] = useState(false);
  const set = (patch: Req) => setReq((r) => ({ ...r, ...patch }));
  const setSources = (patch: Req) => setReq((r) => ({ ...r, sources: { ...sourcesOf(r), ...patch } }));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const course = info?.course;
  const courseUnits = course?.units ?? [];
  const units: string[] = req.units;
  const unknown = units.filter((u) => !courseUnits.includes(u));
  const toggleUnit = (unit: string) =>
    set({ units: units.includes(unit) ? units.filter((u) => u !== unit) : [...units, unit] });
  const addUnit = () => {
    const unit = newUnit.trim();
    if (unit && !units.includes(unit)) set({ units: [...units, unit] });
    setNewUnit("");
  };
  const sources = sourcesOf(req);
  const sets = info?.questionSets ?? [];
  const toggleSet = (id: string) =>
    setSources({ questionSetIds: sources.questionSetIds.includes(id)
      ? sources.questionSetIds.filter((s) => s !== id) : [...sources.questionSetIds, id] });
  const mix = req.questionMix as Req | undefined;

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <div className="modal composer" onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="Exam request">
        <header className="modal-head">
          <div>
            <div className="eyebrow">New exam request · {course ? `${course.courseCode} ${course.courseTitle}` : "course not indexed"}</div>
            <h2>{scenario ? scenario.title : "Write your own request"}</h2>
            {scenario && <p className="muted">{scenario.summary}</p>}
          </div>
          <button className="close" onClick={onClose} title="Close (Esc)">✕</button>
        </header>

        <div className="composer-body">
          <div className="composer-form">
            <label className="field">
              <span className="field-label">Instructions to the agents</span>
              <textarea className="prompt" rows={4} value={req.instructions} maxLength={2000}
                placeholder="Describe the exam the way you would to a teaching assistant…"
                onChange={(e) => set({ instructions: e.target.value })} />
              <span className="hint">Free text. The Request Analyst reads it first and decides to proceed, ask back or reject.</span>
            </label>

            <div className="field-row">
              <label className="field grow">
                <span className="field-label">Exam title</span>
                <input value={req.examTitle} placeholder="Chosen by the planner if empty" onChange={(e) => set({ examTitle: e.target.value })} />
              </label>
              <div className="field">
                <span className="field-label">Exam type</span>
                <div className="segmented tall">
                  {EXAM_TYPES.map((t) => (
                    <button key={t} className={req.examType === t ? "on" : ""} onClick={() => set({ examType: t })}>{t}</button>
                  ))}
                </div>
              </div>
              <label className="field num">
                <span className="field-label">Minutes</span>
                <input type="number" min={0} max={600} value={req.durationMinutes ?? ""}
                  onChange={(e) => set({ durationMinutes: toNumber(e.target.value) })} />
              </label>
              <label className="field num">
                <span className="field-label">Total marks</span>
                <input type="number" min={1} max={1000} value={req.totalMarks ?? ""}
                  onChange={(e) => set({ totalMarks: toNumber(e.target.value) })} />
              </label>
              <label className="field num">
                <span className="field-label">Problems</span>
                <input type="number" min={1} max={10} value={req.problemCount ?? ""} placeholder="auto"
                  onChange={(e) => set({ problemCount: toNumber(e.target.value) })} />
              </label>
            </div>

            <div className="field">
              <span className="field-label">Units to cover <span className="hint inline">none selected: the planner chooses</span></span>
              <div className="unit-chips">
                {courseUnits.map((u) => (
                  <button key={u} className={`unit-chip ${units.includes(u) ? "on" : ""}`} onClick={() => toggleUnit(u)}>
                    {units.includes(u) ? "✓ " : ""}{u}
                  </button>
                ))}
                {unknown.map((u) => (
                  <button key={u} className="unit-chip unknown" title="Not a unit of this course. Click to remove." onClick={() => toggleUnit(u)}>
                    ⚠ {u} ✕
                  </button>
                ))}
                <input className="unit-add" value={newUnit} placeholder="+ other unit" onChange={(e) => setNewUnit(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addUnit()} onBlur={addUnit} />
              </div>
              {unknown.length > 0 && <span className="hint warn">{unknown.join(", ")} {unknown.length > 1 ? "are not units" : "is not a unit"} of this course: the analyst will ask back.</span>}
            </div>

            <div className="field-row">
              <div className="field">
                <span className="field-label">Question mix</span>
                <label className="check">
                  <input type="checkbox" checked={!mix} onChange={(e) => set({ questionMix: e.target.checked ? undefined : { mcq: 2, trueFalse: 1, freeForm: 1 } })} />
                  Let the planner decide
                </label>
                {mix && (
                  <div className="mix">
                    {MIX_KEYS.map(([key, label]) => (
                      <label key={key}>
                        {label}
                        <input type="number" min={0} max={40} value={mix[key] ?? 0}
                          onChange={(e) => set({ questionMix: { ...mix, [key]: toNumber(e.target.value) ?? 0 } })} />
                      </label>
                    ))}
                  </div>
                )}
              </div>
              <div className="field grow">
                <span className="field-label">Course material the agents may search</span>
                <div className="checks">
                  <label className="check"><input type="checkbox" checked={sources.useLectures} onChange={(e) => setSources({ useLectures: e.target.checked })} /> Lectures</label>
                  <label className="check"><input type="checkbox" checked={sources.useBanks} onChange={(e) => setSources({ useBanks: e.target.checked })} /> Question bank</label>
                  <label className="check"><input type="checkbox" checked={sources.usePastExams} onChange={(e) => setSources({ usePastExams: e.target.checked })} /> Past exams</label>
                </div>
                {sets.length > 0 && (
                  <div className="unit-chips small-chips">
                    {sets.map((s) => (
                      <button key={s.externalId} className={`unit-chip ${sources.questionSetIds.includes(s.externalId) ? "on" : ""}`}
                        title={`${s.title} · ${s.questionCount} questions`} onClick={() => toggleSet(s.externalId)}>
                        {s.kind === "PastExam" ? "Past exam" : "Bank"}: {s.externalId}
                      </button>
                    ))}
                    <span className="hint inline">none selected: every set</span>
                  </div>
                )}
                {!sources.useLectures && !sources.useBanks && !sources.usePastExams && (
                  <span className="hint warn">No material selected: a pre-check stops the run before any model call.</span>
                )}
              </div>
            </div>

            <div className="field">
              <span className="field-label">Bank questions</span>
              <div className="segmented tall fit">
                <button className={req.reuseMode === "NewOnly" ? "on" : ""} onClick={() => set({ reuseMode: "NewOnly" })}>Write only new questions</button>
                <button className={req.reuseMode === "AllowBankReuse" ? "on" : ""} onClick={() => set({ reuseMode: "AllowBankReuse" })}>May reuse bank questions</button>
              </div>
            </div>
          </div>

          <aside className="composer-side">
            <div className="pane-title">The request the agents receive</div>
            <p className="muted small">
              A <Mono>GenerationRequest</Mono> from the HTTP contract, validated before the graph starts. It becomes the
              first checkpoint of a new LangGraph thread.
            </p>
            <button className="link" onClick={() => setShowJson(!showJson)}>{showJson ? "Hide JSON" : "Show JSON"}</button>
            {showJson && <JsonView value={wireRequest(req)} open={2} />}
            {scenario && (
              <>
                <div className="pane-title spaced">Expected path</div>
                <div className="scenario-path">{scenario.path}</div>
                <div className="tags">{scenario.shows.map((s) => <span key={s} className="tag">{s}</span>)}</div>
              </>
            )}
          </aside>
        </div>

        <footer className="modal-foot">
          {error ? <div className="error">{error}</div> : !info?.llmReady && (
            <div className="warn-box small">No model configured: only the no-sources pre-check can run.</div>
          )}
          <span className="spacer" />
          <button className="plain" onClick={onClose}>Cancel</button>
          <button className="primary big" disabled={busy || !course} onClick={() => onGenerate(wireRequest(req))}>
            {busy ? "Starting…" : "Generate exam ▶"}
          </button>
        </footer>
      </div>
    </div>
  );
}
