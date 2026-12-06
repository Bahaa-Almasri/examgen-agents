import { useMemo } from "react";
import { walkedEdges, visitCounts } from "../derive";
import { AGENTS } from "../meta";
import type { AgentName, Graph, GraphNode, RunEvent, StepEvent } from "../types";

const W = 132;
const H = 34;
const R = 13;
const END_BOTTOM = "__end_bottom__";

type Pt = [number, number];

const POS: Record<string, Pt> = {
  __start__: [150, 48],
  load_context: [290, 48],
  finish_clarify: [730, 48],
  finish_reject: [950, 48],
  __end__: [1140, 48],
  intake: [290, 135],
  interpret_feedback: [950, 135],
  planner_tools: [510, 205],
  planner_prepare: [290, 270],
  planner: [510, 270],
  plan_finalize: [730, 270],
  author_tools: [510, 340],
  author_finalize: [290, 405],
  author: [510, 405],
  author_prepare: [730, 405],
  queue_revisions: [950, 405],
  reviewer_tools: [510, 480],
  reviewer_prepare: [290, 545],
  reviewer: [510, 545],
  review_finalize: [730, 545],
  assemble: [950, 545],
  [END_BOTTOM]: [1140, 545],
};

const LANES: { label: string; agent: AgentName; y: number; h: number }[] = [
  { label: "Entry & exits", agent: "Orchestrator", y: 22, h: 52 },
  { label: "Request Analyst", agent: "RequestAnalyst", y: 110, h: 50 },
  { label: "Exam Planner", agent: "ExamPlanner", y: 180, h: 115 },
  { label: "Question Author", agent: "QuestionAuthor", y: 315, h: 115 },
  { label: "Quality Reviewer", agent: "QualityReviewer", y: 455, h: 115 },
];

const CUSTOM: Record<string, string> = {
  "load_context>interpret_feedback": "M 356,56 C 560,95 800,105 884,132",
  "intake>finish_clarify": "M 356,128 C 520,122 680,100 705,65",
  "intake>finish_reject": "M 356,140 C 600,140 860,105 920,65",
  "interpret_feedback>finish_clarify": "M 905,118 C 880,90 790,85 760,65",
  "interpret_feedback>planner_prepare": "M 884,142 C 600,165 340,165 315,253",
  "interpret_feedback>author_prepare": "M 960,152 C 960,300 775,320 775,388",
  "finish_clarify>__end__": "M 760,31 C 830,0 1080,0 1131,39",
  "planner>planner_tools": "M 498,253 L 498,222",
  "planner_tools>planner": "M 522,222 L 522,253",
  "planner_tools>plan_finalize": "M 576,205 C 650,205 700,222 712,253",
  "author>author_tools": "M 498,388 L 498,357",
  "author_tools>author": "M 522,357 L 522,388",
  "author_tools>author_finalize": "M 444,340 C 370,340 320,360 308,388",
  "author_finalize>author_prepare": "M 310,422 C 310,455 715,455 715,422",
  "reviewer>reviewer_tools": "M 498,528 L 498,497",
  "reviewer_tools>reviewer": "M 522,497 L 522,528",
  "reviewer_tools>review_finalize": "M 576,480 C 650,480 700,497 712,528",
  "review_finalize>queue_revisions": "M 770,528 C 800,480 930,470 945,422",
};

const isTerminal = (id: string) => id === "__start__" || id === "__end__" || id === END_BOTTOM;

function clip(from: Pt, to: Pt, id: string): Pt {
  const [x, y] = from;
  const dx = to[0] - x;
  const dy = to[1] - y;
  if (isTerminal(id)) {
    const length = Math.hypot(dx, dy) || 1;
    return [x + (dx / length) * R, y + (dy / length) * R];
  }
  const scale = Math.min(dx ? W / 2 / Math.abs(dx) : Infinity, dy ? H / 2 / Math.abs(dy) : Infinity);
  return [x + dx * scale, y + dy * scale];
}

function edgePath(source: string, target: string): string {
  const custom = CUSTOM[`${source}>${target}`];
  if (custom) return custom;
  const a = POS[source];
  const b = POS[target];
  const start = clip(a, b, source);
  const end = clip(b, a, target);
  return `M ${start[0]},${start[1]} L ${end[0]},${end[1]}`;
}

const endFor = (source: string) => (source === "assemble" ? END_BOTTOM : "__end__");

interface Props {
  graph: Graph;
  events: RunEvent[];
  steps: StepEvent[];
  current: StepEvent | null;
  onSelectNode: (node: string) => void;
}

export function GraphView({ graph, events, steps, current, onSelectNode }: Props) {
  const walked = useMemo(() => walkedEdges(events), [events]);
  const visits = useMemo(() => visitCounts(steps), [steps]);
  const agentOf = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const hasRun = steps.length > 0;
  const lastEdge = useMemo(() => {
    if (!current) return null;
    const index = events.findIndex((e) => e.seq === current.seq);
    const previous = index > 0 ? events[index - 1] : null;
    return previous && previous.kind === "step" ? `${previous.node}>${current.node}` : `__start__>${current.node}`;
  }, [events, current]);
  const nextNodes = new Set(current?.checkpoint.next ?? []);
  const isEnd = current !== null && current.checkpoint.next.length === 0;

  const nodes: (GraphNode & { draw: string })[] = graph.nodes.flatMap((n) =>
    n.id === "__end__" ? [{ ...n, draw: "__end__" }, { ...n, draw: END_BOTTOM }] : [{ ...n, draw: n.id }],
  );

  const colorOf = (id: string) => AGENTS[(agentOf.get(id)?.agent ?? "Orchestrator") as AgentName].color;

  return (
    <div className="graph-wrap">
      <svg viewBox="0 0 1200 585" className="graph" role="img" aria-label="LangGraph workflow">
        <defs>
          {["#94a3b8", ...Object.values(AGENTS).map((a) => a.color)].map((color) => (
            <marker key={color} id={`arrow-${color.slice(1)}`} viewBox="0 0 10 10" refX="9" refY="5"
              markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill={color} />
            </marker>
          ))}
        </defs>

        {LANES.map((lane) => {
          const color = AGENTS[lane.agent].color;
          return (
            <g key={lane.label}>
              <rect x={8} y={lane.y} width={1184} height={lane.h} rx={12} fill={`${color}0d`} stroke={`${color}26`} />
              <rect x={8} y={lane.y} width={5} height={lane.h} rx={2} fill={color} opacity={0.7} />
              <text x={24} y={lane.y + lane.h / 2 + 4} className="lane-label" fill={color}>
                {lane.label}
              </text>
            </g>
          );
        })}

        {graph.edges.map((edge) => {
          const target = edge.target === "__end__" ? endFor(edge.source) : edge.target;
          const key = `${edge.source}>${edge.target}`;
          const count = walked.get(key) ?? 0;
          const active = count > 0;
          const color = active ? colorOf(edge.source) : "#94a3b8";
          const latest = key === lastEdge || (isEnd && current && key === `${current.node}>__end__`);
          return (
            <path
              key={key}
              d={edgePath(edge.source, target)}
              fill="none"
              stroke={color}
              strokeWidth={active ? 2.4 : 1.3}
              strokeDasharray={edge.conditional && !active ? "5 4" : undefined}
              opacity={hasRun && !active ? 0.45 : 1}
              markerEnd={`url(#arrow-${color.slice(1)})`}
              className={latest ? "edge-latest" : undefined}
            >
              <title>
                {edge.source} → {edge.target}
                {edge.conditional ? " (conditional)" : ""}
                {count ? ` · walked ${count}×` : ""}
              </title>
            </path>
          );
        })}

        {nodes.map((node) => {
          const [x, y] = POS[node.draw] ?? [600, 300];
          const color = AGENTS[node.agent].color;
          const count = visits.get(node.id) ?? 0;
          const isCurrent = current?.node === node.id || (isEnd && node.draw === endFor(current?.node ?? ""));
          const isNext = nextNodes.has(node.id);
          if (isTerminal(node.draw)) {
            const reached = node.id === "__start__" ? hasRun : isEnd && node.draw === endFor(current?.node ?? "");
            return (
              <g key={node.draw}>
                <circle cx={x} cy={y} r={R} fill={reached ? "#0f172a" : "#fff"} stroke="#0f172a" strokeWidth={1.5} />
                <text x={x} y={y + 30} className="terminal-label">
                  {node.id === "__start__" ? "START" : "END"}
                </text>
              </g>
            );
          }
          const dim = hasRun && count === 0 && !isNext;
          const fill = node.kind === "llm" ? color : node.kind === "tools" ? "#ffffff" : `${color}14`;
          const text = node.kind === "llm" ? "#ffffff" : node.kind === "tools" ? color : "#0f172a";
          return (
            <g key={node.draw} className="node" opacity={dim ? 0.38 : 1} onClick={() => onSelectNode(node.id)}>
              <title>
                {node.id} · {AGENTS[node.agent].label} · {node.kind === "llm" ? "LLM call" : node.kind === "tools" ? "tool execution" : "deterministic code"}
                {count ? ` · visited ${count}×` : ""}
              </title>
              {isCurrent && (
                <rect x={x - W / 2 - 5} y={y - H / 2 - 5} width={W + 10} height={H + 10} rx={13}
                  fill="none" stroke={color} strokeWidth={3} className="pulse" />
              )}
              {isNext && !isCurrent && (
                <rect x={x - W / 2 - 4} y={y - H / 2 - 4} width={W + 8} height={H + 8} rx={12}
                  fill="none" stroke={color} strokeWidth={1.6} strokeDasharray="4 3" className="next-ring" />
              )}
              <rect x={x - W / 2} y={y - H / 2} width={W} height={H} rx={9} fill={fill} stroke={color}
                strokeWidth={node.kind === "llm" ? 0 : 1.6} strokeDasharray={node.kind === "tools" ? "4 2.5" : undefined} />
              <text x={x} y={y + 4.5} className="node-label" fill={text}>
                {node.id}
              </text>
              {count > 0 && (
                <g>
                  <circle cx={x + W / 2 - 1} cy={y - H / 2 + 1} r={10} fill="#0f172a" />
                  <text x={x + W / 2 - 1} y={y - H / 2 + 4.5} className="count-label">
                    {count}
                  </text>
                </g>
              )}
            </g>
          );
        })}
      </svg>
      <div className="legend">
        <span><i className="lg lg-llm" /> LLM call</span>
        <span><i className="lg lg-tools" /> Tool execution (ToolNode)</span>
        <span><i className="lg lg-code" /> Deterministic code</span>
        <span><i className="lg-line dashed" /> Conditional edge</span>
        <span><i className="lg-line solid" /> Walked in this run</span>
        <span><i className="lg lg-current" /> Current step</span>
        <span><i className="lg lg-next" /> Next (from the checkpoint)</span>
        <span className="muted">Number = times visited</span>
      </div>
    </div>
  );
}
