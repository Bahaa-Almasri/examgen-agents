import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Info, Material, MaterialChunk, MaterialQuestion } from "../types";
import { Empty, Mono } from "./common";

type Pick = { kind: "doc"; id: string } | { kind: "set"; id: string } | { kind: "add" };

const slug = (name: string) =>
  name.replace(/\.[^.]+$/, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "upload";

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(new Error("The file could not be read."));
    reader.readAsDataURL(file);
  });
}

function AddMaterial({ info, fileTypes, onAdded }: { info: Info | null; fileTypes: string[]; onAdded: (pick: Pick) => void }) {
  const [mode, setMode] = useState<"lecture" | "set">("lecture");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [unit, setUnit] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const choose = (f: File | null) => {
    setFile(f);
    setMessage(null);
    if (f && mode === "lecture") setTitle(f.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " "));
  };

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      if (mode === "lecture") {
        const id = slug(file.name);
        const { document, ms } = await api.uploadDocument({
          externalId: id, title: title.trim() || file.name, unit: unit || null, filename: file.name,
          dataBase64: await readBase64(file),
        });
        setMessage({ ok: true, text: `Indexed “${document.title}”: ${document.chunkCount} chunks embedded and stored in ${ms} ms.` });
        onAdded({ kind: "doc", id: document.externalId });
      } else {
        const body = JSON.parse(await file.text());
        const { questionSet, ms } = await api.importSet(slug(file.name), body);
        setMessage({ ok: true, text: `Imported “${questionSet.title}”: ${questionSet.questionCount} questions embedded in ${ms} ms.` });
        onAdded({ kind: "set", id: questionSet.externalId });
      }
      setFile(null);
    } catch (e) {
      setMessage({ ok: false, text: e instanceof SyntaxError ? "That file is not valid JSON." : (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="add-material">
      <h2>Add course material</h2>
      <p className="muted">
        New material is split into chunks, embedded and stored in the vector database. The agents' search tools
        find it straight away.
      </p>
      <div className="segmented tall fit">
        <button className={mode === "lecture" ? "on" : ""} onClick={() => { setMode("lecture"); setFile(null); }}>Lecture file</button>
        <button className={mode === "set" ? "on" : ""} onClick={() => { setMode("set"); setFile(null); }}>Question bank or past exam (JSON)</button>
      </div>
      <label className="file-drop">
        <input type="file" accept={mode === "lecture" ? fileTypes.join(",") : ".json"}
          onChange={(e) => choose(e.target.files?.[0] ?? null)} />
        {file ? <b>{file.name}</b> : <span>Choose a {mode === "lecture" ? fileTypes.join(" / ") : ".json"} file</span>}
      </label>
      {mode === "lecture" && (
        <div className="field-row">
          <label className="field grow">
            <span className="field-label">Title</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Lecture 7 — …" />
          </label>
          <label className="field">
            <span className="field-label">Unit</span>
            <select className="select" value={unit} onChange={(e) => setUnit(e.target.value)}>
              <option value="">(none)</option>
              {info?.course?.units.map((u) => <option key={u} value={u}>{u}</option>)}
            </select>
          </label>
        </div>
      )}
      <button className="primary big" disabled={!file || busy} onClick={submit}>
        {busy ? "Embedding…" : mode === "lecture" ? "Upload and index" : "Import and index"}
      </button>
      {message && <div className={message.ok ? "ok-box" : "error"}>{message.text}</div>}
      <p className="muted small">
        Examples to try: <Mono>examples/material/lec-07-recovery.md</Mono> (unit Transactions &amp; Concurrency) and{" "}
        <Mono>examples/material/bank-recovery.json</Mono>. Then search “write-ahead log” in Tools &amp; RAG.
      </p>
    </div>
  );
}

export function MaterialTab({ info, onChanged }: { info: Info | null; onChanged: () => void }) {
  const [material, setMaterial] = useState<Material | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [chunks, setChunks] = useState<MaterialChunk[] | null>(null);
  const [questions, setQuestions] = useState<MaterialQuestion[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api.material().then(setMaterial).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const documents = material?.documents ?? [];
  const sets = material?.questionSets ?? [];
  const current: Pick | null = pick ?? (documents[0] ? { kind: "doc", id: documents[0].externalId } : null);

  useEffect(() => {
    setChunks(null);
    setQuestions(null);
    if (current?.kind === "doc") api.documentChunks(current.id).then((r) => setChunks(r.chunks)).catch((e: Error) => setError(e.message));
    if (current?.kind === "set") api.setQuestions(current.id).then((r) => setQuestions(r.questions)).catch((e: Error) => setError(e.message));
  }, [current?.kind, current && "id" in current ? current.id : ""]);

  if (material && !material.indexed) return <Empty>The sample course is not indexed yet. Use “Ingest sample course” on the left.</Empty>;
  const store = material?.store;
  const totalChunks = documents.reduce((n, d) => n + d.chunkCount, 0);
  const totalQuestions = sets.reduce((n, s) => n + s.questionCount, 0);
  const doc = current?.kind === "doc" ? documents.find((d) => d.externalId === current.id) : undefined;
  const set = current?.kind === "set" ? sets.find((s) => s.externalId === current.id) : undefined;

  return (
    <div className="tab-body">
      <div className="store-strip">
        <div><b>{documents.length}</b> lectures → <b>{totalChunks}</b> chunks</div>
        <div><b>{sets.length}</b> question sets → <b>{totalQuestions}</b> questions</div>
        <div>Vector DB: <b>{store?.vectorDatabase ?? "…"}</b></div>
        <div>Embeddings: <Mono>{store?.embeddings ?? "…"}</Mono>{store?.dimensions ? ` · ${store.dimensions} dimensions` : ""}</div>
        <div>Chunks of {store?.chunkSize ?? 1000} characters, {store?.chunkOverlap ?? 150} overlap</div>
      </div>
      {error && <div className="error">{error}</div>}
      <div className="material-layout">
        <div className="pane">
          <button className={`add-button ${current?.kind === "add" ? "on" : ""}`} onClick={() => setPick({ kind: "add" })}>
            ＋ Add a lecture or question set
          </button>
          <div className="pane-title spaced">Lectures (searched by <Mono>search_lectures</Mono>)</div>
          {documents.map((d) => (
            <button key={d.externalId} className={`material-item ${current?.kind === "doc" && current.id === d.externalId ? "selected" : ""}`}
              onClick={() => setPick({ kind: "doc", id: d.externalId })}>
              <span className="m-title">{d.title}</span>
              <span className="muted small">{d.unit ?? "no unit"} · {d.chunkCount} chunks{d.pageCount > 1 ? ` · ${d.pageCount} pages` : ""}</span>
            </button>
          ))}
          <div className="pane-title spaced">Question bank and past exams (searched by <Mono>search_question_bank</Mono>)</div>
          {sets.map((s) => (
            <button key={s.externalId} className={`material-item ${current?.kind === "set" && current.id === s.externalId ? "selected" : ""}`}
              onClick={() => setPick({ kind: "set", id: s.externalId })}>
              <span className="m-title">{s.title}</span>
              <span className="muted small">{s.kind === "PastExam" ? `Past exam${s.examType ? ` (${s.examType})` : ""}` : "Question bank"} · {s.questionCount} questions</span>
            </button>
          ))}
        </div>
        <div className="pane">
          {current?.kind === "add" ? (
            <AddMaterial info={info} fileTypes={store?.fileTypes ?? [".md", ".pdf", ".pptx", ".docx", ".txt"]}
              onAdded={(next) => { load(); onChanged(); setTimeout(() => setPick(next), 0); }} />
          ) : doc ? (
            <>
              <div className="detail-head"><h2>{doc.title}</h2><span className="tag">{doc.unit ?? "no unit"}</span></div>
              <p className="muted small">
                <Mono>{doc.externalId}</Mono> · split into {doc.chunkCount} chunks; each chunk is one vector in the{" "}
                <Mono>lectures</Mono> collection, cited as <Mono>{doc.externalId}#0000</Mono>, <Mono>{doc.externalId}#0001</Mono>…
              </p>
              {chunks === null ? <Empty>Loading chunks…</Empty> : chunks.length === 0 ? <Empty>No chunks.</Empty> : (
                <div className="chunks">
                  {chunks.map((c) => (
                    <div key={c.chunkId} className="chunk">
                      <div className="chunk-head"><Mono>{c.chunkId}</Mono>{c.location && <span className="tag">{c.location}</span>}<span className="muted small">{c.text.length} chars</span></div>
                      <div className="chunk-text">{c.text}</div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : set ? (
            <>
              <div className="detail-head"><h2>{set.title}</h2><span className="tag">{set.kind === "PastExam" ? "Past exam" : "Bank"}</span></div>
              <p className="muted small">
                <Mono>{set.externalId}</Mono> · each question is one vector in the <Mono>questions</Mono> collection. The planner
                uses past exams for structure; the reviewer's <Mono>check_novelty</Mono> compares new questions against all of them.
              </p>
              {questions === null ? <Empty>Loading questions…</Empty> : (
                <div className="chunks">
                  {questions.map((q) => (
                    <div key={q.externalId} className="chunk">
                      <div className="chunk-head"><Mono>{q.externalId}</Mono><span className="tag">{q.type}</span>{q.difficulty && <span className="tag">{q.difficulty}</span>}{q.unit && <span className="tag">{q.unit}</span>}</div>
                      <div className="chunk-text">{q.text}</div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <Empty>Pick a lecture or question set.</Empty>
          )}
        </div>
      </div>
    </div>
  );
}
