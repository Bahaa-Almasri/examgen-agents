import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { preview } from "../derive";
import { shortId } from "../meta";
import type { Checkpoint, Run, StepEvent } from "../types";
import { Empty, Mono, Section, Stat } from "./common";

interface Props {
  run: Run;
  steps: StepEvent[];
  current: StepEvent | null;
  onSelect: (seq: number) => void;
}

function display(value: unknown): string {
  if (Array.isArray(value)) return value.length ? `[${value.join(", ")}]` : "[]";
  if (value && typeof value === "object") return preview(value, 120);
  return value === null || value === undefined ? "None" : String(value);
}

export function StateTab({ run, steps, current, onSelect }: Props) {
  const [checkpoints, setCheckpoints] = useState<Checkpoint[]>([]);
  const [error, setError] = useState("");
  const running = run.generation.status === "Running";
  const lastSeq = steps.length ? steps[steps.length - 1].seq : 0;

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      api.checkpoints(run.generationId)
        .then((items) => { if (!cancelled) { setCheckpoints(items); setError(""); } })
        .catch((e: Error) => { if (!cancelled) setError(e.message); });
    }, running ? 400 : 0);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [run.generationId, running, lastSeq]);

  const visible = useMemo(
    () => checkpoints.filter((c) => c.seq === null || c.seq <= lastSeq),
    [checkpoints, lastSeq],
  );
  const selected = visible.find((c) => current && c.seq === current.seq) ?? visible[0];
  const parent = selected ? checkpoints.find((c) => c.id === selected.parentId) : undefined;
  const event = selected ? steps.find((s) => s.seq === selected.seq) : undefined;
  // the thread's first input checkpoint holds no state yet, so count turns over the step checkpoints only
  const turns = new Set(checkpoints.filter((c) => c.seq !== null).map((c) => c.turn)).size;

  // keep the selected checkpoint in view by scrolling the list pane only
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const pane = listRef.current;
    const row = pane?.querySelector<HTMLElement>(".checkpoint.selected");
    if (!pane || !row) return;
    const top = row.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop;
    if (top < pane.scrollTop || top + row.offsetHeight > pane.scrollTop + pane.clientHeight) {
      pane.scrollTop = top - pane.clientHeight / 2;
    }
  }, [selected?.id]);

  return (
    <div className="state-layout">
      <div className="pane" ref={listRef}>
        <div className="pane-title">Checkpoint history · newest first</div>
        {error && <div className="error small">{error}</div>}
        <div className="checkpoints">
          {visible.map((c) => (
            <button key={c.id} className={`checkpoint ${c === selected ? "selected" : ""}`}
              onClick={() => c.seq !== null && onSelect(c.seq)} disabled={c.seq === null}>
              <span className="seq">{c.step ?? "–"}</span>
              <span className="cp-node">{c.node ?? (c.source === "input" ? "input (turn start)" : c.source ?? "")}</span>
              <Mono title={c.id}>{shortId(c.id, 13)}</Mono>
              <span className="cp-next">→ {c.next.length ? c.next.join(", ") : "END"}</span>
            </button>
          ))}
          {!visible.length && !error && <Empty>No checkpoints yet.</Empty>}
        </div>
      </div>
      <div className="pane">
        <div className="stats-row">
          <Stat label="thread_id" value={<Mono>{shortId(run.generationId, 14)}</Mono>} hint={run.generationId} />
          <Stat label="checkpointer" value="MemorySaver" hint="LangGraph's in-memory checkpointer, one thread per generation" />
          <Stat label="checkpoints" value={checkpoints.length} />
          <Stat label="turns on this thread" value={turns} />
        </div>
        <p className="muted small">
          LangGraph saves a checkpoint after every step. A feedback turn invokes the same <Mono>thread_id</Mono>,
          so the graph resumes from the latest checkpoint instead of starting over: the plan, drafts and reviews are
          still in the state.
        </p>
        {selected ? (
          <>
            <Section title={<>State at checkpoint <Mono>{shortId(selected.id, 18)}</Mono> (step {selected.step}, turn {selected.turn})</>}
              aside={<span className="muted small">changed since the parent checkpoint are highlighted</span>}>
              <table className="grid-table state-table">
                <thead><tr><th>field</th><th>value</th></tr></thead>
                <tbody>
                  {Object.entries(selected.state).map(([key, value]) => {
                    const changed = parent && JSON.stringify(parent.state[key]) !== JSON.stringify(value);
                    return (
                      <tr key={key} className={changed ? "changed" : ""}>
                        <td><Mono>{key}</Mono></td>
                        <td>{display(value)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </Section>
            {event && (
              <Section title={<>Partial update written by <Mono>{event.node}</Mono></>}>
                <table className="grid-table">
                  <thead><tr><th>key</th><th>reducer</th><th>value</th></tr></thead>
                  <tbody>
                    {event.update.map((u) => (
                      <tr key={u.key}>
                        <td><Mono>{u.key}</Mono></td>
                        <td><span className={`reducer ${u.reducer === "replace" ? "" : "merge"}`}>{u.reducer}</span></td>
                        <td>{u.summary}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}
          </>
        ) : (
          <Empty>Pick a checkpoint.</Empty>
        )}
      </div>
    </div>
  );
}
