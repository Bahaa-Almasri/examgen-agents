import { useState } from "react";
import { AGENTS, shortId } from "../meta";
import type { StepEvent } from "../types";
import { AgentChip, Empty, JsonView, KindTag, Mono, Section } from "./common";
import { MessageCard } from "./MessageCard";

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function StepDetail({ step }: { step: StepEvent | null }) {
  const [hoverCall, setHoverCall] = useState<string | null>(null);
  if (!step) return <Empty>Start a scenario or pick a step to inspect it.</Empty>;
  const route = step.route;
  return (
    <div className="step-detail">
      <div className="detail-head">
        <h2>
          <span className="seq big">{step.seq}</span> {step.node}
        </h2>
        <AgentChip agent={step.agent} />
        <KindTag kind={step.nodeKind} />
        <span className="muted">turn {step.turn} · {step.at.toFixed(1)}s into the turn</span>
      </div>
      <p className="muted small">{AGENTS[step.agent].role}</p>

      <div className="detail-columns">
        <div>
          <div className="detail-grid">
            <Section title="Checkpoint saved after this step">
              <table className="kv">
                <tbody>
                  <tr><th>checkpoint_id</th><td><Mono title={step.checkpoint.id ?? ""}>{shortId(step.checkpoint.id, 18)}</Mono></td></tr>
                  <tr><th>step</th><td>{step.checkpoint.step}</td></tr>
                  <tr><th>next</th><td>{step.checkpoint.next.length ? step.checkpoint.next.join(", ") : "END"}</td></tr>
                </tbody>
              </table>
            </Section>
            <Section title="Routing">
              {route.router ? (
                <div className="route-box">
                  <Mono>{route.router}()</Mono> → <b>{route.chosen}</b>
                  <div className="muted small">{route.reason}</div>
                  <div className="route-options">
                    {route.options.map((o) => (
                      <span key={o} className={`opt ${o === route.chosen ? "on" : ""}`}>{o}</span>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="route-box">
                  fixed edge → <b>{route.chosen === "__end__" ? "END" : route.chosen}</b>
                </div>
              )}
            </Section>
          </div>

          <Section title={`State update returned by the node (${step.update.length} keys)`}>
            <table className="grid-table">
              <thead><tr><th>key</th><th>reducer</th><th>value</th></tr></thead>
              <tbody>
                {step.update.map((u) => (
                  <tr key={u.key}>
                    <td><Mono>{u.key}</Mono></td>
                    <td><span className={`reducer ${u.reducer === "replace" ? "" : "merge"}`}>{u.reducer}</span></td>
                    <td>{u.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>

          {step.structured.map((s) => (
            <Section key={s.schema + s.key} title={<>Structured output: <Mono>{s.schema}</Mono>{s.key ? ` (${s.key})` : ""}</>}>
              <JsonView value={s.data} open={1} />
            </Section>
          ))}

          {step.codeTools.map((tool) => (
            <Section key={tool.name} title={<>Tool called from code: <Mono>{tool.name}</Mono></>}>
              <p className="muted small">{tool.purpose}</p>
              {tool.result !== null && tool.result !== undefined && (
                <JsonView value={typeof tool.result === "string" ? safeParse(tool.result) : tool.result} open={1} />
              )}
            </Section>
          ))}
        </div>

        <div>
          <Section title={`Messages added to the agent's history (${step.messages.length})`}>
            {step.messages.length === 0 ? (
              <Empty>This step added no messages.</Empty>
            ) : (
              step.messages.map((m, i) => (
                <MessageCard key={m.id ?? i} message={m} highlight={hoverCall} onHoverCall={setHoverCall} meta={m.channel} />
              ))
            )}
          </Section>
        </div>
      </div>
    </div>
  );
}
