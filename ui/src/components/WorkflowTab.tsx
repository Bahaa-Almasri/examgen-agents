import { AGENT_ORDER, AGENTS } from "../meta";
import type { Graph, RunEvent, StepEvent } from "../types";
import { GraphView } from "./GraphView";
import { StepDetail } from "./StepDetail";
import { Timeline } from "./Timeline";

interface Props {
  graph: Graph;
  events: RunEvent[];
  steps: StepEvent[];
  current: StepEvent | null;
  onSelect: (seq: number) => void;
}

export function WorkflowTab({ graph, events, steps, current, onSelect }: Props) {
  const selectNode = (node: string) => {
    const last = [...steps].reverse().find((s) => s.node === node);
    if (last) onSelect(last.seq);
  };
  return (
    <div className="workflow">
      <div className="wf-top">
        <GraphView graph={graph} events={events} steps={steps} current={current} onSelectNode={selectNode} />
        <div className="pane timeline-pane">
          <div className="pane-title">Execution trace · one row per graph step</div>
          <Timeline events={events} selected={current?.seq ?? null} onSelect={onSelect} />
        </div>
      </div>
      <div className="agent-strip">
        {AGENT_ORDER.map((agent) => {
          const mine = steps.filter((s) => s.agent === agent);
          const llm = mine.filter((s) => s.nodeKind === "llm").length;
          const calls = mine.reduce((n, s) => n + s.messages.reduce((m, msg) => m + msg.toolCalls.length, 0), 0);
          const outputs = mine.flatMap((s) => s.structured.map((o) => o.schema + (o.key ? ` ${o.key}` : "")));
          const meta = AGENTS[agent];
          return (
            <div key={agent} className={`agent-card ${current?.agent === agent ? "active" : ""}`} style={{ borderTopColor: meta.color }}>
              <div className="agent-line">
                <span className="agent-name" style={{ color: meta.color }}>{meta.label}</span>
                <span className="agent-out" title={outputs.join(", ")}>{outputs.length ? `→ ${outputs[outputs.length - 1]}` : ""}</span>
              </div>
              <div className="agent-role">{meta.role}</div>
              <div className="agent-stats">
                <span><b>{mine.length}</b> steps</span>
                <span><b>{llm}</b> LLM calls</span>
                <span><b>{calls}</b> tool calls</span>
              </div>
            </div>
          );
        })}
      </div>
      <div className="pane detail-pane">
        <StepDetail step={current} />
      </div>
    </div>
  );
}
