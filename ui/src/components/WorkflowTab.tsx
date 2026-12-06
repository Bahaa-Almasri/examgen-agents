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
          <div className="pane-title">Steps, in order · click one to inspect it</div>
          <Timeline events={events} selected={current?.seq ?? null} onSelect={onSelect} />
        </div>
      </div>
      <div className="pane detail-pane">
        <StepDetail step={current} />
      </div>
    </div>
  );
}
