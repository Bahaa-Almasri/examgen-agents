export type AgentName = "RequestAnalyst" | "ExamPlanner" | "QuestionAuthor" | "QualityReviewer" | "Orchestrator";
export type NodeKind = "llm" | "tools" | "code";
export type MessageType = "SystemMessage" | "HumanMessage" | "AIMessage" | "ToolMessage";
export type Status = "Running" | "Completed" | "NeedsClarification" | "Rejected" | "Failed";

export interface GraphNode {
  id: string;
  agent: AgentName;
  kind: NodeKind;
}

export interface GraphEdge {
  source: string;
  target: string;
  conditional: boolean;
  label: string | null;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface Message {
  id: string | null;
  channel: string;
  agent: AgentName;
  type: MessageType;
  content: string;
  chars: number;
  toolCalls: ToolCall[];
  toolCallId: string | null;
  toolName: string | null;
  status: "success" | "error" | null;
}

export interface UpdateEntry {
  key: string;
  reducer: string;
  summary: string;
}

export interface DeltaEntry {
  key: string;
  before: unknown;
  after: unknown;
}

export interface StructuredOutput {
  field: string;
  schema: string;
  key: string | null;
  data: any;
}

export interface CodeTool {
  name: string;
  purpose: string;
  result: unknown;
}

export interface Route {
  router: string | null;
  chosen: string;
  options: string[];
  reason: string;
}

export interface UsageStats {
  llm_calls: number;
  tool_calls: number;
  input_tokens: number;
  output_tokens: number;
}

export interface StepEvent {
  kind: "step";
  seq: number;
  at: number;
  turn: number;
  node: string;
  agent: AgentName;
  nodeKind: NodeKind;
  messages: Message[];
  update: UpdateEntry[];
  delta: DeltaEntry[];
  state: Record<string, unknown>;
  structured: StructuredOutput[];
  codeTools: CodeTool[];
  checkpoint: { id: string | null; step: number | null; next: string[] };
  route: Route;
  usage: UsageStats;
}

export interface TurnEvent {
  kind: "turn";
  seq: number;
  at: number;
  turn: number;
  input:
    | { type: "request"; request: Record<string, unknown> }
    | { type: "feedback"; message: string }
    | { type: "resume"; error: string | null; next: string[] };
}

export type RunEvent = StepEvent | TurnEvent;

export interface DraftOption {
  optionText: string;
  isCorrect: boolean;
  orderIndex: number;
}

export interface Citation {
  sourceKind: string;
  sourceId: string;
  title: string;
  location?: string | null;
  chunkId: string;
}

export interface DraftQuestion {
  key: string;
  questionText: string;
  questionType: "Mcq" | "TrueFalse" | "FreeForm";
  unit: string;
  difficulty: string;
  bloomLevel: string;
  gradeWeight: number;
  estimatedMinutes: number;
  correctAnswer: string;
  answerFormat?: string | null;
  options: DraftOption[];
  rationale?: string | null;
  citations: Citation[];
  novelty?: { maxSimilarity: number; verdict: string; closestSourceId?: string | null; closestSourceTitle?: string | null } | null;
}

export interface DraftProblem {
  key: string;
  problemNumber: number;
  problemLabel: string;
  problemIntro: string;
  estimatedMinutes: number;
  questions: DraftQuestion[];
}

export interface ExamDraft {
  examTitle: string;
  examType: string;
  durationMinutes: number;
  totalMarks: number;
  studentInstructions?: string | null;
  problems: DraftProblem[];
  warnings: string[];
}

export interface ReportIssue {
  problemKey?: string | null;
  questionKey?: string | null;
  severity: string;
  category: string;
  message: string;
}

export interface QualityReport {
  approved: boolean;
  overallScore: number;
  revisionRounds: number;
  issues: ReportIssue[];
}

export interface Generation {
  generationId: string;
  courseId: string;
  status: Status;
  turn: number;
  draftVersion: number;
  progress: {
    currentStep: string | null;
    completedSteps: string[];
    revisionRound: number;
    problemsDone: number;
    problemsTotal: number;
  };
  clarification?: { questions: string[] } | null;
  rejection?: { reason: string } | null;
  error?: string | null;
  draft?: ExamDraft | null;
  report?: QualityReport | null;
  usage: { llmCalls: number; toolCalls: number; inputTokens: number; outputTokens: number; elapsedSeconds: number };
}

export interface Run {
  generationId: string;
  title: string;
  scenarioId: string | null;
  createdAt: string;
  generation: Generation;
  events: RunEvent[];
  paths: string[];
  recorded: boolean;
  resumeFrom?: string[];
}

export interface RunSummary {
  generationId: string;
  title: string;
  scenarioId: string | null;
  createdAt: string;
  status: Status;
  turn: number;
  recorded: boolean;
  paths: string[];
}

export interface Scenario {
  id: string;
  title: string;
  file: string;
  path: string;
  summary: string;
  shows: string[];
  feedback: string[];
  llm: boolean;
  request: Record<string, unknown>;
}

export interface Info {
  courseId: string;
  course: {
    courseCode: string;
    courseTitle: string;
    units: string[];
    documentCount: number;
    lectureChunkCount: number;
    bankQuestionCount: number;
    pastExamQuestionCount: number;
  } | null;
  documents: { externalId: string; kind: string; title: string; unit?: string | null; chunkCount: number }[];
  questionSets: { externalId: string; kind: string; title: string; questionCount: number }[];
  indexStatus: string;
  llmProvider: string;
  llmModel: string;
  llmReady: boolean;
  llmMaxRpm: number;
  embeddings: string;
  maxRevisionRounds: number;
  novelty: { similar: number; tooSimilar: number };
  toolRounds: { planner: number; author: number; reviewer: number };
}

export interface Checkpoint {
  id: string;
  parentId: string | null;
  step: number | null;
  source: string | null;
  next: string[];
  createdAt: string;
  node: string | null;
  seq: number | null;
  turn: number;
  state: Record<string, unknown>;
}

export interface SchemaInfo {
  doc: string;
  schema: Record<string, unknown>;
  wire: Record<string, unknown> | null;
}

export interface SearchHit {
  id: string;
  title: string;
  source: string;
  location: string | null;
  unit: string | null;
  text: string;
  similarity: number;
}

export interface SearchResult {
  query: string;
  target: "lectures" | "questions";
  embeddings: string;
  dimensions: number;
  vectorPreview: number[];
  ms: number;
  hits: SearchHit[];
}

export interface MaterialDocument {
  externalId: string;
  kind: string;
  title: string;
  unit?: string | null;
  pageCount: number;
  chunkCount: number;
  warnings: string[];
  indexedAt: string;
}

export interface MaterialSet {
  externalId: string;
  kind: "Bank" | "PastExam";
  title: string;
  examType?: string | null;
  heldOn?: string | null;
  questionCount: number;
  units: string[];
  warnings: string[];
  indexedAt: string;
}

export interface Material {
  indexed: boolean;
  documents?: MaterialDocument[];
  questionSets?: MaterialSet[];
  store?: {
    vectorDatabase: string;
    collections: string[];
    embeddings: string;
    dimensions: number | null;
    chunkSize: number;
    chunkOverlap: number;
    fileTypes: string[];
  };
}

export interface MaterialChunk {
  chunkId: string;
  index: number;
  location: string | null;
  text: string;
}

export interface MaterialQuestion {
  externalId: string;
  type: string;
  unit: string | null;
  difficulty: string | null;
  text: string;
}
