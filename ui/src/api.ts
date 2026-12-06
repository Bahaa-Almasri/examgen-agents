import type {
  Checkpoint, Graph, Info, Material, MaterialChunk, MaterialDocument, MaterialQuestion, MaterialSet, Run, RunSummary,
  Scenario, SchemaInfo, SearchResult,
} from "./types";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/ui-api${path}`, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body?.error ?? `Request failed (${response.status})`);
  }
  return body as T;
}

const post = <T,>(path: string, data: unknown) => call<T>(path, { method: "POST", body: JSON.stringify(data) });

export const api = {
  info: () => call<Info>("/info"),
  graph: () => call<Graph>("/graph"),
  scenarios: () => call<Scenario[]>("/scenarios"),
  schemas: () => call<Record<string, SchemaInfo>>("/schemas"),
  runs: () => call<RunSummary[]>("/runs"),
  run: (id: string, after = 0) => call<Run>(`/runs/${id}?after=${after}`),
  checkpoints: (id: string) => call<Checkpoint[]>(`/runs/${id}/checkpoints`),
  start: (body: { scenarioId?: string | null; request?: unknown; title?: string }) =>
    post<{ generationId: string }>("/runs", body),
  feedback: (id: string, message: string) => post<{ generationId: string }>(`/runs/${id}/feedback`, { message }),
  resume: (id: string) => post<{ generationId: string }>(`/runs/${id}/resume`, {}),
  material: () => call<Material>("/material"),
  documentChunks: (id: string) => call<{ chunks: MaterialChunk[]; note?: string }>(`/material/documents/${encodeURIComponent(id)}`),
  setQuestions: (id: string) => call<{ questions: MaterialQuestion[] }>(`/material/question-sets/${encodeURIComponent(id)}`),
  uploadDocument: (body: { externalId: string; title: string; unit: string | null; filename: string; dataBase64: string }) =>
    post<{ document: MaterialDocument; ms: number }>("/material/documents", body),
  importSet: (externalId: string, body: unknown) =>
    post<{ questionSet: MaterialSet; ms: number }>("/material/question-sets", { externalId, body }),
  ingestSample: () => post<{ documents: number; questionSets: number }>("/ingest-sample", {}),
  search: (q: string, target: "lectures" | "questions", k: number, unit: string) =>
    call<SearchResult>(
      `/rag/search?${new URLSearchParams({ q, target, k: String(k), ...(unit ? { unit } : {}) })}`,
    ),
};
