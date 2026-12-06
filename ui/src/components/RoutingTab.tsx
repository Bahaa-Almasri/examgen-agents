import { ALL_PATHS, AGENTS } from "../meta";
import type { RunSummary, StepEvent } from "../types";
import { Empty, Mono, Section } from "./common";

interface Props {
  steps: StepEvent[];
  runs: RunSummary[];
  currentId: string | null;
  livePaths: string[];
  onSelect: (seq: number) => void;
}

export function RoutingTab({ steps, runs, currentId, livePaths, onSelect }: Props) {
  const decisions = steps.filter((s) => s.route.router);
  const rows = runs.map((r) => (r.generationId === currentId ? { ...r, paths: livePaths } : r));
  const covered = new Set(rows.flatMap((r) => r.paths));

  return (
    <div className="tab-body routing">
      <Section title="Execution paths covered" aside={<span className="muted small">{covered.size} of {ALL_PATHS.length} route types seen across the listed runs</span>}>
        {rows.length === 0 ? (
          <Empty>Run the scenarios to fill this matrix.</Empty>
        ) : (
          <div className="matrix-wrap">
            <table className="grid-table coverage">
              <thead>
                <tr>
                  <th>run</th>
                  {ALL_PATHS.map((p) => <th key={p.tag} className={covered.has(p.tag) ? "hit" : ""}>{p.label}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.generationId} className={r.generationId === currentId ? "selected" : ""}>
                    <td className="run-cell">{r.title} <span className="muted small">· {r.status}</span></td>
                    {ALL_PATHS.map((p) => <td key={p.tag} className="mark">{r.paths.includes(p.tag) ? "✔" : ""}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title={`Conditional edges evaluated in this run (${decisions.length})`}
        aside={<span className="muted small">Routers are plain functions of the state; the graph calls them after a node finishes</span>}>
        {decisions.length === 0 ? (
          <Empty>No routing decisions yet.</Empty>
        ) : (
          <table className="grid-table clickable decisions">
            <thead>
              <tr><th>step</th><th>after node</th><th>router</th><th>state it read</th><th>branch taken</th></tr>
            </thead>
            <tbody>
              {decisions.map((s) => (
                <tr key={s.seq} onClick={() => onSelect(s.seq)}>
                  <td>{s.seq}</td>
                  <td><span className="dot" style={{ background: AGENTS[s.agent].color }} /> <Mono>{s.node}</Mono></td>
                  <td><Mono>{s.route.router}</Mono></td>
                  <td className="reason">{s.route.reason}</td>
                  <td>
                    <div className="route-options">
                      {s.route.options.map((o) => (
                        <span key={o} className={`opt ${o === s.route.chosen ? "on" : ""}`}>{o === "__end__" ? "END" : o}</span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
