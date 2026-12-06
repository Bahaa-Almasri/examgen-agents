import { useMemo, useState } from "react";
import { messageRecords } from "../derive";
import { AGENT_ORDER, AGENTS, MESSAGE_TYPES } from "../meta";
import type { AgentName, MessageType, StepEvent } from "../types";
import { Empty, Mono } from "./common";
import { MessageCard } from "./MessageCard";

const TYPES = Object.keys(MESSAGE_TYPES) as MessageType[];

export function MessagesTab({ steps }: { steps: StepEvent[] }) {
  const records = useMemo(() => messageRecords(steps), [steps]);
  const [agent, setAgent] = useState<AgentName>("ExamPlanner");
  const [hidden, setHidden] = useState<Set<MessageType>>(new Set());
  const [hoverCall, setHoverCall] = useState<string | null>(null);

  const count = (a: AgentName, t?: MessageType) => records.filter((m) => m.agent === a && (!t || m.type === t)).length;
  const shown = records.filter((m) => m.agent === agent && !hidden.has(m.type));
  const toggle = (t: MessageType) => {
    const next = new Set(hidden);
    next.has(t) ? next.delete(t) : next.add(t);
    setHidden(next);
  };

  let lastSeq = -1;
  return (
    <div className="messages-layout">
      <div className="pane">
        <div className="pane-title">Message types per agent</div>
        <table className="grid-table matrix">
          <thead>
            <tr>
              <th>agent</th>
              {TYPES.map((t) => <th key={t} style={{ color: MESSAGE_TYPES[t].color }}>{MESSAGE_TYPES[t].short}</th>)}
            </tr>
          </thead>
          <tbody>
            {AGENT_ORDER.map((a) => (
              <tr key={a} className={a === agent ? "selected" : ""} onClick={() => setAgent(a)}>
                <td><span className="dot" style={{ background: AGENTS[a].color }} /> {AGENTS[a].label}</td>
                {TYPES.map((t) => <td key={t} className="num">{count(a, t)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="explain">
          <p><b>SystemMessage</b>: the agent's role and rules.</p>
          <p><b>HumanMessage</b>: the task the graph builds for it (request, plan slots, review notes), with untrusted text fenced.</p>
          <p><b>AIMessage</b>: the model's reply, either <i>tool calls</i> or a final answer that becomes structured output.</p>
          <p><b>ToolMessage</b>: a tool's result, linked to the call by <Mono>tool_call_id</Mono>.</p>
          <p className="muted">Each agent keeps its own history (a separate <Mono>add_messages</Mono> channel). The author's history is cleared for every problem and the reviewer's for every round.</p>
        </div>
      </div>
      <div className="pane">
        <div className="messages-toolbar">
          <b style={{ color: AGENTS[agent].color }}>{AGENTS[agent].label}</b>
          <span className="muted">{count(agent)} messages</span>
          <span className="spacer" />
          {TYPES.map((t) => (
            <button key={t} className={`type-toggle ${hidden.has(t) ? "off" : ""}`} style={{ borderColor: MESSAGE_TYPES[t].color, color: MESSAGE_TYPES[t].color }}
              onClick={() => toggle(t)}>
              {t}
            </button>
          ))}
        </div>
        {shown.length === 0 && <Empty>No messages for this agent yet.</Empty>}
        <div className="message-list">
          {shown.map((m, i) => {
            const header = m.seq !== lastSeq ? (
              <div className="message-divider" key={`d${m.seq}-${i}`}>
                step {m.seq} · <Mono>{m.node}</Mono> · turn {m.turn}
              </div>
            ) : null;
            lastSeq = m.seq;
            return (
              <div key={`${m.seq}-${i}`}>
                {header}
                <MessageCard message={m} highlight={hoverCall} onHoverCall={setHoverCall} />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
