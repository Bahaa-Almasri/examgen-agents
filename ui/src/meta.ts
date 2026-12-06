import type { AgentName, MessageType, NodeKind } from "./types";

export const AGENTS: Record<AgentName, { label: string; color: string; role: string }> = {
  RequestAnalyst: { label: "Request Analyst", color: "#0284c7", role: "Reads the request, decides proceed / clarify / reject" },
  ExamPlanner: { label: "Exam Planner", color: "#7c3aed", role: "Searches the course and plans problems and question slots" },
  QuestionAuthor: { label: "Question Author", color: "#059669", role: "Writes each problem, grounded in retrieved material" },
  QualityReviewer: { label: "Quality Reviewer", color: "#d97706", role: "Checks grounding, keys and novelty; asks for revisions" },
  Orchestrator: { label: "Orchestrator", color: "#64748b", role: "Deterministic graph code: pre-checks, routing, assembly" },
};

export const AGENT_ORDER: AgentName[] = ["RequestAnalyst", "ExamPlanner", "QuestionAuthor", "QualityReviewer"];

export const MESSAGE_TYPES: Record<MessageType, { short: string; color: string }> = {
  SystemMessage: { short: "System", color: "#475569" },
  HumanMessage: { short: "Human", color: "#2563eb" },
  AIMessage: { short: "AI", color: "#c026d3" },
  ToolMessage: { short: "Tool", color: "#ea580c" },
};

export const NODE_KINDS: Record<NodeKind, string> = {
  llm: "LLM call",
  tools: "Tool execution",
  code: "Deterministic code",
};

export const STATUS_COLORS: Record<string, string> = {
  Running: "#2563eb",
  Completed: "#059669",
  NeedsClarification: "#d97706",
  Rejected: "#dc2626",
  Failed: "#dc2626",
};

export const ALL_PATHS: { tag: string; label: string }[] = [
  { tag: "pre-check", label: "Pre-check stop" },
  { tag: "clarify", label: "Clarify" },
  { tag: "reject", label: "Reject" },
  { tag: "proceed", label: "Proceed" },
  { tag: "tool loop", label: "Agent ⇄ tools" },
  { tag: "next problem", label: "Next problem" },
  { tag: "revision loop", label: "Revision loop" },
  { tag: "assemble", label: "Assemble" },
  { tag: "feedback: revise", label: "Feedback → revise" },
  { tag: "feedback: replan", label: "Feedback → replan" },
  { tag: "feedback: clarify", label: "Feedback → clarify" },
];

export function shortId(id: string | null | undefined, size = 8): string {
  if (!id) return "—";
  return id.length > size ? `${id.slice(0, size)}…` : id;
}
