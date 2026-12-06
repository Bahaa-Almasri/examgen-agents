import { useEffect, useRef } from "react";
import { AGENTS } from "../meta";
import type { RunEvent, StepEvent } from "../types";

function stepSummary(step: StepEvent): string {
  const calls = step.messages.reduce((n, m) => n + m.toolCalls.length, 0);
  const results = step.messages.filter((m) => m.type === "ToolMessage").length;
  if (step.structured.length) return step.structured.map((s) => s.schema + (s.key ? ` ${s.key}` : "")).join(", ");
  if (calls) return `${calls} tool call${calls > 1 ? "s" : ""}`;
  if (results) return `${results} tool result${results > 1 ? "s" : ""}`;
  if (step.route.router) return `→ ${step.route.chosen}`;
  return step.update.map((u) => u.key).filter((k) => k !== "step_log").slice(0, 3).join(", ");
}

interface Props {
  events: RunEvent[];
  selected: number | null;
  onSelect: (seq: number) => void;
}

export function Timeline({ events, selected, onSelect }: Props) {
  const listRef = useRef<HTMLDivElement>(null);
  // keep the selected row in view by scrolling the list only, never the page
  useEffect(() => {
    const list = listRef.current;
    const row = list?.querySelector<HTMLElement>(`[data-seq="${selected}"]`);
    if (!list || !row) return;
    const top = row.offsetTop;
    if (top < list.scrollTop || top + row.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = top - list.clientHeight / 2;
    }
  }, [selected, events.length]);

  return (
    <div className="timeline" ref={listRef}>
      {events.map((event) =>
        event.kind === "turn" ? (
          <div key={event.seq} className="turn-row">
            <span className={`turn-pill ${event.input.type === "resume" ? "resume" : ""}`}>
              {event.input.type === "resume" ? "Resume" : `Turn ${event.turn}`}
            </span>
            {event.input.type === "request" ? "new request"
              : event.input.type === "feedback" ? <>feedback: “{event.input.message}”</>
              : <>from the last checkpoint → {event.input.next.join(", ")}</>}
          </div>
        ) : (
          <button
            key={event.seq}
            data-seq={event.seq}
            className={`step-row ${selected === event.seq ? "selected" : ""}`}
            onClick={() => onSelect(event.seq)}
          >
            <span className="seq">{event.seq}</span>
            <span className="dot" style={{ background: AGENTS[event.agent].color }} />
            <span className="step-node">{event.node}</span>
            <span className={`kind-dot kind-${event.nodeKind}`} title={event.nodeKind} />
            <span className="step-summary">{stepSummary(event)}</span>
            <span className="step-time">{event.at.toFixed(1)}s</span>
          </button>
        ),
      )}
    </div>
  );
}
