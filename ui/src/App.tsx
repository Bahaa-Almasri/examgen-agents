import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { Empty, Mono, Stat } from "./components/common";
import { ExamTab } from "./components/ExamTab";
import { MaterialTab } from "./components/MaterialTab";
import { MessagesTab } from "./components/MessagesTab";
import { RequestBanner } from "./components/RequestBanner";
import { RequestComposer } from "./components/RequestComposer";
import { RoutingTab } from "./components/RoutingTab";
import { Sidebar } from "./components/Sidebar";
import { StateTab } from "./components/StateTab";
import { StructuredTab } from "./components/StructuredTab";
import { ToolsTab } from "./components/ToolsTab";
import { WorkflowTab } from "./components/WorkflowTab";
import { structuredRecords, stepsOf } from "./derive";
import { AGENT_ORDER, AGENTS, STATUS_COLORS } from "./meta";
import { blankRequest, type Req } from "./request";
import type { ExamDraft, Graph, Info, QualityReport, Run, RunEvent, RunSummary, Scenario, SchemaInfo } from "./types";

type Tab = "workflow" | "material" | "tools" | "messages" | "state" | "structured" | "routing" | "exam";

const TABS: { id: Tab; label: string; req?: string }[] = [
  { id: "workflow", label: "Agents at work", req: "1" },
  { id: "material", label: "Course material", req: "2" },
  { id: "tools", label: "Tools & RAG", req: "2" },
  { id: "messages", label: "Messages", req: "3" },
  { id: "state", label: "State & checkpoints", req: "4" },
  { id: "structured", label: "Structured output", req: "5" },
  { id: "routing", label: "Routing", req: "6" },
  { id: "exam", label: "The exam", req: "✓" },
];

const lastSeq = (events: RunEvent[]) => (events.length ? events[events.length - 1].seq : 0);

function merge(prev: Run, data: Run): Run {
  const seen = lastSeq(prev.events);
  return { ...data, events: [...prev.events, ...data.events.filter((e) => e.seq > seen)] };
}

const initial = new URLSearchParams(window.location.search);

export default function App() {
  const [info, setInfo] = useState<Info | null>(null);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [schemas, setSchemas] = useState<Record<string, SchemaInfo>>({});
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [tab, setTab] = useState<Tab>((TABS.find((t) => t.id === initial.get("tab"))?.id ?? "workflow") as Tab);
  const [selected, setSelected] = useState<number | null>(initial.get("step") ? Number(initial.get("step")) : null);
  const [follow, setFollow] = useState(!initial.get("step"));
  const [cursor, setCursor] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [composer, setComposer] = useState<{ scenario: Scenario | null; request: Req; key: number } | null>(null);
  const [composeError, setComposeError] = useState("");

  const refreshRuns = useCallback(() => {
    api.runs().then(setRuns).catch(() => undefined);
  }, []);

  const fail = (e: unknown) => setError((e as Error).message);

  const openRun = useCallback(async (id: string) => {
    try {
      const data = await api.run(id);
      setRun(data);
      setCursor(null);
      setPlaying(false);
      setFollow(id !== initial.get("run") || !initial.get("step"));
      setError("");
    } catch (e) {
      fail(e);
    }
  }, []);

  useEffect(() => {
    Promise.all([api.info(), api.graph(), api.scenarios(), api.schemas(), api.runs()])
      .then(([i, g, s, sc, r]) => {
        setInfo(i);
        setGraph(g);
        setScenarios(s);
        setSchemas(sc);
        setRuns(r);
      })
      .catch(fail);
    const id = initial.get("run");
    if (id) openRun(id);
  }, [openRun]);

  // ?compose=<scenario id> opens that exam request on load
  useEffect(() => {
    const wanted = initial.get("compose");
    const scenario = scenarios.find((s) => s.id === wanted);
    if (scenario && info) {
      initial.delete("compose");
      setComposer({ scenario, request: scenario.request as Req, key: Date.now() });
    }
  }, [scenarios, info]);

  // poll a live run until its turn ends
  const status = run?.generation.status;
  useEffect(() => {
    if (!run || run.recorded || status !== "Running") return;
    const id = run.generationId;
    const timer = setTimeout(async () => {
      try {
        const data = await api.run(id, lastSeq(run.events));
        setRun((prev) => (prev && prev.generationId === id ? merge(prev, data) : prev));
        if (data.generation.status !== "Running") refreshRuns();
      } catch (e) {
        fail(e);
        setRun((prev) => (prev ? { ...prev } : prev));
      }
    }, 700);
    return () => clearTimeout(timer);
  }, [run, status, refreshRuns]);

  // replay
  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setCursor((c) => (c ?? 0) + 1), 900 / speed);
    return () => clearInterval(timer);
  }, [playing, speed]);
  useEffect(() => {
    if (playing && run && cursor !== null && cursor >= run.events.length) {
      setPlaying(false);
      setCursor(null);
    }
  }, [cursor, playing, run]);

  useEffect(() => {
    const params = new URLSearchParams();
    if (run) params.set("run", run.generationId);
    if (tab !== "workflow") params.set("tab", tab);
    const query = params.toString();
    window.history.replaceState(null, "", query ? `?${query}` : window.location.pathname);
  }, [run?.generationId, tab]);

  const events = run?.events ?? [];
  const visible = useMemo(() => (cursor === null ? events : events.slice(0, cursor)), [events, cursor]);
  const steps = useMemo(() => stepsOf(visible), [visible]);
  const current = useMemo(() => {
    if (follow || selected === null) return steps[steps.length - 1] ?? null;
    return steps.find((s) => s.seq === selected) ?? steps[steps.length - 1] ?? null;
  }, [steps, selected, follow]);
  const select = useCallback((seq: number) => {
    setSelected(seq);
    setFollow(false);
  }, []);

  const outputs = useMemo(() => structuredRecords(steps), [steps]);
  const draft = ([...outputs].reverse().find((o) => o.schema === "ExamDraft")?.data ?? null) as ExamDraft | null;
  const report = ([...outputs].reverse().find((o) => o.schema === "QualityReport")?.data ?? null) as QualityReport | null;
  const running = status === "Running";
  const ended = !!run && cursor === null && !running;
  const usage = steps[steps.length - 1]?.usage;

  const compose = (scenario: Scenario | null, request?: Req) => {
    setComposeError("");
    setComposer({
      scenario,
      request: request ?? (scenario ? (scenario.request as Req) : blankRequest(info?.courseId ?? "db101")),
      key: Date.now(),
    });
  };
  const closeComposer = useCallback(() => setComposer(null), []);

  const start = async (scenario: Scenario | null, request: Req) => {
    setBusy(true);
    setComposeError("");
    try {
      const title = scenario?.title ?? (request.examTitle || "Custom request");
      const { generationId } = await api.start({ scenarioId: scenario?.id ?? null, request, title });
      setComposer(null);
      setRun(await api.run(generationId));
      setCursor(null);
      setPlaying(false);
      setFollow(true);
      setTab("workflow");
      refreshRuns();
    } catch (e) {
      setComposeError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sendFeedback = async (message: string) => {
    if (!run) return;
    setBusy(true);
    setError("");
    try {
      await api.feedback(run.generationId, message);
      const data = await api.run(run.generationId, lastSeq(run.events));
      setRun((prev) => (prev ? merge(prev, data) : data));
      setCursor(null);
      setFollow(true);
      setTab("workflow");
      refreshRuns();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const resumeRun = async () => {
    if (!run) return;
    setBusy(true);
    setError("");
    try {
      await api.resume(run.generationId);
      const data = await api.run(run.generationId, lastSeq(run.events));
      setRun((prev) => (prev ? merge(prev, data) : data));
      setCursor(null);
      setFollow(true);
      refreshRuns();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const ingest = async () => {
    setBusy(true);
    try {
      await api.ingestSample();
      setInfo(await api.info());
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const position = cursor ?? events.length;
  const seek = (value: number) => {
    setPlaying(false);
    setFollow(true);
    setCursor(value >= events.length ? null : Math.max(1, value));
  };
  const replay = () => {
    if (playing) {
      setPlaying(false);
      return;
    }
    setFollow(true);
    setCursor(cursor === null ? 1 : cursor);
    setPlaying(true);
  };

  // keyboard: 1-8 switch tabs, ←/→ step through events, space plays the replay
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (composer) return;
      const target = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      const index = Number(e.key) - 1;
      if (index >= 0 && index < TABS.length) setTab(TABS[index].id);
      if (!run || running) return;
      if (e.key === "ArrowLeft") seek(position - 1);
      if (e.key === "ArrowRight") seek(position + 1);
      if (e.key === " ") {
        e.preventDefault();
        replay();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">EG</span>
          <div>
            <b>ExamGen agents</b>
            <small>LangGraph multi-agent exam drafting · demo console</small>
          </div>
        </div>
        <div className="run-head">
          {run ? (
            <>
              <span className="run-name">{run.title}</span>
              <span className="pill" style={{ background: cursor !== null ? "#475569" : STATUS_COLORS[run.generation.status] }}>
                {cursor !== null ? "Replay" : run.generation.status}
              </span>
              {running && run.generation.progress.currentStep && (
                <span className="muted">running <Mono>{run.generation.progress.currentStep}</Mono></span>
              )}
              {run.recorded && <span className="muted small">saved run</span>}
            </>
          ) : (
            <span className="muted">Open an exam request on the left, then press Generate exam</span>
          )}
        </div>
        {run && <div className="counters">
          <Stat label="LLM calls" value={usage?.llm_calls ?? 0} />
          <Stat label="tool calls" value={usage?.tool_calls ?? 0} />
          <Stat label="tokens" value={usage ? (usage.input_tokens + usage.output_tokens).toLocaleString() : 0} />
          <Stat label="steps" value={steps.length} />
        </div>}
        <div className="model">
          <div className="muted small">model</div>
          <Mono>{info?.llmModel || "not set"}</Mono>
        </div>
      </header>

      <div className="body">
        <Sidebar info={info} scenarios={scenarios} runs={runs} run={run} busy={busy} onCompose={(s) => compose(s)}
          onOpen={openRun} onFeedback={sendFeedback} onResume={resumeRun} onIngest={ingest} />

        <main className="main">
          <nav className="tabs">
            {TABS.map((t) => (
              <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)}>
                {t.req && <span className="req">{t.req}</span>}
                {t.label}
              </button>
            ))}
          </nav>

          {run && (
            <div className="playback">
              <button onClick={() => seek(1)} disabled={running} title="First event">⏮</button>
              <button onClick={() => seek(position - 1)} disabled={running} title="Back one event (←)">◀</button>
              <button className="primary" onClick={replay} disabled={running || events.length < 2} title="Replay (space)">
                {playing ? "❚❚ Pause" : "▶ Replay"}
              </button>
              <button onClick={() => seek(position + 1)} disabled={running} title="Forward one event (→)">▶</button>
              <input type="range" min={1} max={Math.max(1, events.length)} value={position} disabled={running}
                onChange={(e) => seek(Number(e.target.value))} />
              <span className="muted small">event {position} / {events.length}</span>
              <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                {[1, 2, 4, 8].map((s) => <option key={s} value={s}>{s}×</option>)}
              </select>
              <button className={follow ? "on" : ""} onClick={() => { setFollow(true); if (!playing) setCursor(null); }}>
                {running ? "● Follow live" : "Show latest"}
              </button>
            </div>
          )}

          {run && (
            <RequestBanner run={run} info={info} events={visible} current={current} ended={ended} replaying={cursor !== null}
              onEdit={(request) => compose(scenarios.find((x) => x.id === run.scenarioId) ?? null, request)} />
          )}

          {error && (
            <div className="error banner">
              {error} <button className="link" onClick={() => setError("")}>dismiss</button>
            </div>
          )}

          <div className="content">
            {!run && tab === "workflow" && (
              <Welcome onStart={() => { const quiz = scenarios.find((x) => x.id === "quiz"); if (quiz) compose(quiz); }}
                ready={!!info?.course} />
            )}
            {run && tab === "workflow" && graph && (
              <WorkflowTab graph={graph} events={visible} steps={steps} current={current} onSelect={select} />
            )}
            {tab === "material" && <MaterialTab info={info} onChanged={() => { api.info().then(setInfo).catch(() => undefined); }} />}
            {tab === "tools" && <ToolsTab steps={steps} info={info} />}
            {tab === "messages" && <MessagesTab steps={steps} />}
            {tab === "state" && (run ? <StateTab run={run} steps={steps} current={current} onSelect={select} /> : <Empty>Run a scenario first.</Empty>)}
            {tab === "structured" && <StructuredTab steps={steps} schemas={schemas} />}
            {tab === "routing" && (
              <RoutingTab steps={steps} runs={runs} currentId={run?.generationId ?? null} livePaths={run?.paths ?? []} onSelect={(seq) => { select(seq); setTab("workflow"); }} />
            )}
            {tab === "exam" && <ExamTab draft={draft} report={report} generation={run?.generation ?? null} ended={ended} />}
          </div>
        </main>
      </div>

      {composer && (
        <RequestComposer key={composer.key} info={info} scenario={composer.scenario} initial={composer.request}
          busy={busy} error={composeError} onGenerate={(request) => start(composer.scenario, request)} onClose={closeComposer} />
      )}
    </div>
  );
}

function Welcome({ onStart, ready }: { onStart: () => void; ready: boolean }) {
  return (
    <div className="welcome">
      <h1>Four AI agents draft an exam together</h1>
      <p className="lead">
        An instructor describes the exam they want. A LangGraph workflow passes the request through four agents that
        search the course material, write the questions and review them, and returns a draft for the instructor.
      </p>
      <div className="welcome-agents">
        {AGENT_ORDER.map((agent, i) => (
          <div key={agent} className="welcome-agent" style={{ borderTopColor: AGENTS[agent].color }}>
            <span className="welcome-num" style={{ background: AGENTS[agent].color }}>{i + 1}</span>
            <b style={{ color: AGENTS[agent].color }}>{AGENTS[agent].label}</b>
            <span>{AGENTS[agent].role}</span>
          </div>
        ))}
      </div>
      <ol className="welcome-steps">
        <li><b>Pick an exam request</b> on the left, or write your own, and press <b>Generate exam</b>.</li>
        <li><b>Watch the agents work</b>: the graph lights up step by step, and the banner says what is happening.</li>
        <li><b>Look inside</b> with the tabs: tools and RAG, messages, state and checkpoints, structured output and routing.</li>
      </ol>
      <button className="primary big" onClick={onStart} disabled={!ready}>Open the quiz request ▸</button>
    </div>
  );
}
