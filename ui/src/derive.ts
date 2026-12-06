import type { AgentName, Message, RunEvent, StepEvent, StructuredOutput, ToolCall } from "./types";

export const stepsOf = (events: RunEvent[]): StepEvent[] =>
  events.filter((e): e is StepEvent => e.kind === "step");

export interface ToolRecord {
  callId: string;
  name: string;
  args: Record<string, unknown>;
  agent: AgentName;
  seq: number;
  node: string;
  turn: number;
  result: Message | null;
  resultSeq: number | null;
  byCode: false;
}

export interface CodeToolRecord {
  name: string;
  purpose: string;
  result: unknown;
  agent: AgentName;
  seq: number;
  node: string;
  turn: number;
  byCode: true;
}

/** Every tool call the LLMs made, paired with the ToolMessage that answered it. */
export function toolRecords(steps: StepEvent[]): ToolRecord[] {
  const records: ToolRecord[] = [];
  const byId = new Map<string, ToolRecord>();
  for (const step of steps) {
    for (const message of step.messages) {
      if (message.type === "AIMessage") {
        message.toolCalls.forEach((call: ToolCall) => {
          const record: ToolRecord = {
            callId: call.id,
            name: call.name,
            args: call.args,
            agent: message.agent,
            seq: step.seq,
            node: step.node,
            turn: step.turn,
            result: null,
            resultSeq: null,
            byCode: false,
          };
          records.push(record);
          if (call.id) byId.set(call.id, record);
        });
      } else if (message.type === "ToolMessage" && message.toolCallId) {
        const record = byId.get(message.toolCallId);
        if (record) {
          record.result = message;
          record.resultSeq = step.seq;
        }
      }
    }
  }
  return records;
}

export function codeToolRecords(steps: StepEvent[]): CodeToolRecord[] {
  return steps.flatMap((step) =>
    step.codeTools.map((tool) => ({ ...tool, agent: step.agent, seq: step.seq, node: step.node, turn: step.turn, byCode: true as const })),
  );
}

export interface MessageRecord extends Message {
  seq: number;
  node: string;
  turn: number;
}

export function messageRecords(steps: StepEvent[]): MessageRecord[] {
  return steps.flatMap((step) => step.messages.map((m) => ({ ...m, seq: step.seq, node: step.node, turn: step.turn })));
}

export interface StructuredRecord extends StructuredOutput {
  seq: number;
  node: string;
  agent: AgentName;
  turn: number;
}

export function structuredRecords(steps: StepEvent[]): StructuredRecord[] {
  return steps.flatMap((step) =>
    step.structured.map((s) => ({ ...s, seq: step.seq, node: step.node, agent: step.agent, turn: step.turn })),
  );
}

/** Edges the run walked through, with how often. "__start__" and "__end__" included. */
export function walkedEdges(events: RunEvent[]): Map<string, number> {
  const counts = new Map<string, number>();
  const bump = (key: string) => counts.set(key, (counts.get(key) ?? 0) + 1);
  let previous: string | null = null;
  for (const event of events) {
    if (event.kind === "turn") {
      // a resumed turn continues from the step that failed, so its first edge starts where the run stopped
      if (event.input.type !== "resume") previous = "__start__";
      continue;
    }
    if (previous) bump(`${previous}>${event.node}`);
    previous = event.node;
    if (event.checkpoint.next.length === 0) {
      bump(`${event.node}>__end__`);
      previous = null;
    }
  }
  return counts;
}

export function visitCounts(steps: StepEvent[]): Map<string, number> {
  const counts = new Map<string, number>();
  steps.forEach((s) => counts.set(s.node, (counts.get(s.node) ?? 0) + 1));
  return counts;
}

export function tryParseJson(text: string): unknown {
  const trimmed = text.trim();
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return undefined;
  try {
    return JSON.parse(trimmed);
  } catch {
    return undefined;
  }
}

export function formatArgs(args: Record<string, unknown>, limit = 90): string {
  const text = Object.entries(args)
    .map(([k, v]) => `${k}=${typeof v === "string" ? JSON.stringify(v) : JSON.stringify(v)}`)
    .join(", ");
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

export function preview(value: unknown, limit = 80): string {
  if (value === null || value === undefined) return "—";
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

const AGENT_LABEL: Record<AgentName, string> = {
  RequestAnalyst: "Request Analyst",
  ExamPlanner: "Exam Planner",
  QuestionAuthor: "Question Author",
  QualityReviewer: "Quality Reviewer",
  Orchestrator: "Orchestrator",
};

const NODE_TEXT: Record<string, string> = {
  load_context: "Loaded the course profile (course_catalog, called from code) and ran the deterministic pre-checks.",
  finish_clarify: "The turn ends in NeedsClarification: the instructor is asked a question before anything is drafted.",
  finish_reject: "The turn ends in Rejected: the request is refused and nothing is drafted.",
  queue_revisions: "The reviewer's notes are queued: the flagged problems go back to the Question Author.",
};

/** One plain sentence on what a graph step did, for viewers who don't read the trace. */
export function describeStep(step: StepEvent): string {
  if (NODE_TEXT[step.node]) return NODE_TEXT[step.node];
  const agent = AGENT_LABEL[step.agent];
  const calls = step.messages.flatMap((m) => m.toolCalls);
  const results = step.messages.filter((m) => m.type === "ToolMessage");
  const prompt = step.messages.filter((m) => m.type === "SystemMessage" || m.type === "HumanMessage");
  if (step.structured.length) {
    const outputs = step.structured.map((s) => s.schema + (s.key ? ` ${s.key}` : "")).join(", ");
    return step.nodeKind === "llm" || step.agent !== "Orchestrator"
      ? `The ${agent} returned validated structured output: ${outputs}.`
      : `Graph code assembled ${outputs} from the agents' outputs.`;
  }
  if (calls.length) {
    const list = calls.map((c) => `${c.name}(${formatArgs(c.args, 48)})`).join(", ");
    return `The ${agent} (LLM) asked for ${calls.length} tool call${calls.length > 1 ? "s" : ""}: ${list}.`;
  }
  if (results.length) {
    const names = [...new Set(results.map((m) => m.toolName ?? "tool"))].join(", ");
    return `The ToolNode ran ${names} and returned ${results.length} result${results.length > 1 ? "s" : ""} to the ${agent}.`;
  }
  if (prompt.length) {
    return `Built the ${agent}'s prompt: ${prompt.map((m) => m.type).join(" + ")} added to its message history.`;
  }
  if (step.codeTools.length) {
    return `${step.node} called ${step.codeTools.map((t) => t.name).join(", ")} from code.`;
  }
  if (step.route.router) return `${step.route.router}() chose ${step.route.chosen}: ${step.route.reason}.`;
  if (step.nodeKind === "llm") return `The ${agent} (LLM) replied.`;
  const keys = step.update.map((u) => u.key).filter((k) => k !== "step_log");
  return `${step.node} updated ${keys.slice(0, 4).join(", ") || "the state"}.`;
}
