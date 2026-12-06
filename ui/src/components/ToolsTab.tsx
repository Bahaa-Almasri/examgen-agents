import { useMemo, useState } from "react";
import { api } from "../api";
import { codeToolRecords, formatArgs, toolRecords, tryParseJson, type CodeToolRecord, type ToolRecord } from "../derive";
import type { Info, SearchResult, StepEvent } from "../types";
import { AgentChip, Empty, JsonView, Mono, Section } from "./common";

type Row = ToolRecord | CodeToolRecord;

const TOOL_INFO: Record<string, string> = {
  search_lectures: "Vector search over lecture chunks (Chroma, cosine, MMR)",
  search_question_bank: "Vector search over bank and past-exam questions",
  course_catalog: "Units, documents and question counts of the course",
  check_novelty: "Embedding similarity of new questions to every existing one",
  calculate: "Safe arithmetic for worked answers",
};

function hitTitle(hit: Record<string, unknown>): string {
  return String(hit.chunkId ?? hit.citeAs ?? hit.key ?? hit.questionId ?? "");
}

function ResultView({ value }: { value: unknown }) {
  if (Array.isArray(value) && value.length && typeof value[0] === "object") {
    return (
      <div className="hits">
        {value.map((raw, i) => {
          const hit = raw as Record<string, unknown>;
          const text = (hit.text ?? hit.questionText) as string | undefined;
          if (!text && hit.maxSimilarity === undefined) return <JsonView key={i} value={hit} open={1} />;
          return (
            <div key={i} className="hit">
              <div className="hit-head">
                <span className="rank">#{i + 1}</span>
                <Mono>{hitTitle(hit)}</Mono>
                {hit.title ? <span>{String(hit.title)}</span> : null}
                {hit.setTitle ? <span>{String(hit.setTitle)}</span> : null}
                {hit.unit ? <span className="tag">{String(hit.unit)}</span> : null}
                {hit.location ? <span className="tag">{String(hit.location)}</span> : null}
                {typeof hit.maxSimilarity === "number" && (
                  <span className="tag">max similarity {hit.maxSimilarity.toFixed(3)}</span>
                )}
                {hit.verdict ? <span className={`verdict v-${String(hit.verdict)}`}>{String(hit.verdict)}</span> : null}
              </div>
              {text && <div className="hit-text">{text}</div>}
              {hit.closestSourceId ? (
                <div className="muted small">closest: {String(hit.closestSourceId)} {hit.closestSourceTitle ? `· ${String(hit.closestSourceTitle)}` : ""}</div>
              ) : null}
            </div>
          );
        })}
      </div>
    );
  }
  return <JsonView value={value} open={2} />;
}

function ToolCalls({ steps }: { steps: StepEvent[] }) {
  const rows: Row[] = useMemo(
    () => [...toolRecords(steps), ...codeToolRecords(steps)].sort((a, b) => a.seq - b.seq),
    [steps],
  );
  const [picked, setPicked] = useState<number>(-1);
  const fallback = rows.find((r) => r.name === "search_lectures" && !r.byCode) ?? rows.find((r) => !r.byCode) ?? rows[0];
  const current = rows[picked] ?? fallback;
  const counts = rows.reduce<Record<string, number>>((acc, r) => ({ ...acc, [r.name]: (acc[r.name] ?? 0) + 1 }), {});

  if (!rows.length) return <Empty>No tool calls yet. Run the quiz scenario to see the agents use their tools.</Empty>;
  return (
    <div className="tools-layout">
      <div className="pane">
        <div className="tool-counts">
          {Object.entries(counts).map(([name, n]) => (
            <span key={name} className="tool-count" title={TOOL_INFO[name]}>
              <Mono>{name}</Mono> × {n}
            </span>
          ))}
        </div>
        <table className="grid-table clickable">
          <thead>
            <tr><th>step</th><th>agent</th><th>tool</th><th>arguments</th></tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={`${row.seq}-${i}`} className={row === current ? "selected" : ""} onClick={() => setPicked(i)}>
                <td>{row.seq}</td>
                <td><AgentChip agent={row.agent} compact /></td>
                <td className="nowrap">
                  <Mono>{row.name}</Mono>
                  {row.byCode ? <span className="tag">by code</span> : row.result?.status === "error" ? <span className="status status-error">error</span> : null}
                </td>
                <td className="ellipsis">{row.byCode ? row.purpose : formatArgs(row.args, 70)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pane">
        {current && (
          <>
            <div className="detail-head">
              <h2><Mono>{current.name}</Mono></h2>
              <AgentChip agent={current.agent} />
              <span className="muted">{TOOL_INFO[current.name] ?? ""}</span>
            </div>
            {current.byCode ? (
              <>
                <p className="muted">Called by the <Mono>{current.node}</Mono> node in Python, not chosen by the model: {current.purpose}.</p>
                {current.result !== null && current.result !== undefined && (
                  <Section title="Result">
                    <ResultView value={typeof current.result === "string" ? tryParseJson(current.result) ?? current.result : current.result} />
                  </Section>
                )}
              </>
            ) : (
              <>
                <div className="tool-flow">
                  <div className="flow-box ai">
                    <b>AIMessage</b> (step {current.seq}, <Mono>{current.node}</Mono>) asks for <Mono>{current.name}</Mono> with tool call id <Mono>{current.callId}</Mono>
                  </div>
                  <div className="flow-arrow">↓ ToolNode runs it</div>
                  <div className="flow-box tool">
                    <b>ToolMessage</b> (step {current.resultSeq ?? "…"}) answers <Mono>{current.result?.toolCallId ?? current.callId}</Mono>
                  </div>
                </div>
                <Section title="Arguments (chosen by the model)">
                  <JsonView value={current.args} open={2} />
                </Section>
                <Section title="Result (ToolMessage content)">
                  {current.result ? (
                    <ResultView value={tryParseJson(current.result.content) ?? current.result.content} />
                  ) : (
                    <Empty>Waiting for the tool node.</Empty>
                  )}
                </Section>
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}

const PRESETS = [
  "closure of a set of attributes under functional dependencies",
  "lossless join decomposition into BCNF",
  "LEFT OUTER JOIN keeps rows without a match",
  "conflict serializability and the precedence graph",
  "weak entity with an identifying relationship",
];

function SearchPlayground({ info }: { info: Info | null }) {
  const [query, setQuery] = useState(PRESETS[0]);
  const [target, setTarget] = useState<"lectures" | "questions">("lectures");
  const [unit, setUnit] = useState("");
  const [k, setK] = useState(4);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const search = async (text = query) => {
    setBusy(true);
    setError("");
    try {
      setResult(await api.search(text, target, k, unit));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="playground">
      <p className="muted">
        The same vector index the agents' tools query. Each lecture chunk and question is embedded with{" "}
        <Mono>{info?.embeddings ?? "the embedding model"}</Mono> and stored in Chroma; a query is embedded the same way and
        matched by cosine similarity.
      </p>
      <div className="search-bar">
        <input value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()}
          placeholder="Ask the index something…" />
        <div className="segmented">
          <button className={target === "lectures" ? "on" : ""} onClick={() => setTarget("lectures")}>Lectures</button>
          <button className={target === "questions" ? "on" : ""} onClick={() => setTarget("questions")}>Question bank</button>
        </div>
        <select value={unit} onChange={(e) => setUnit(e.target.value)}>
          <option value="">All units</option>
          {info?.course?.units.map((u) => <option key={u} value={u}>{u}</option>)}
        </select>
        <select value={k} onChange={(e) => setK(Number(e.target.value))}>
          {[3, 4, 5, 8].map((n) => <option key={n} value={n}>top {n}</option>)}
        </select>
        <button className="primary" onClick={() => search()} disabled={busy || !query.trim()}>
          {busy ? "Searching…" : "Search"}
        </button>
      </div>
      <div className="presets">
        {PRESETS.map((p) => (
          <button key={p} className="chip-button" onClick={() => { setQuery(p); search(p); }}>{p}</button>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      {result && (
        <>
          <div className="vector-card">
            <div>
              Query embedding: <b>{result.dimensions}</b>-dimensional vector · <Mono>{result.embeddings}</Mono> · {result.ms} ms
            </div>
            <Mono>[{result.vectorPreview.map((v) => v.toFixed(3)).join(", ")}, …]</Mono>
          </div>
          <div className="hits">
            {result.hits.map((hit, i) => (
              <div key={hit.id} className="hit">
                <div className="hit-head">
                  <span className="rank">#{i + 1}</span>
                  <Mono>{hit.id}</Mono>
                  <span>{hit.title}</span>
                  {hit.unit && <span className="tag">{hit.unit}</span>}
                  {hit.location && <span className="tag">{hit.location}</span>}
                  <span className="sim">
                    <span className="sim-bar"><span style={{ width: `${Math.max(0, hit.similarity) * 100}%` }} /></span>
                    cosine {hit.similarity.toFixed(3)}
                  </span>
                </div>
                <div className="hit-text">{hit.text}</div>
              </div>
            ))}
            {result.hits.length === 0 && <Empty>No matches.</Empty>}
          </div>
        </>
      )}
    </div>
  );
}

export function ToolsTab({ steps, info }: { steps: StepEvent[]; info: Info | null }) {
  const [view, setView] = useState<"calls" | "search">("calls");
  return (
    <div className="tab-body">
      <div className="subtabs">
        <button className={view === "calls" ? "on" : ""} onClick={() => setView("calls")}>Tool calls in this run</button>
        <button className={view === "search" ? "on" : ""} onClick={() => setView("search")}>Vector search (RAG) playground</button>
      </div>
      {view === "calls" ? <ToolCalls steps={steps} /> : <SearchPlayground info={info} />}
    </div>
  );
}
