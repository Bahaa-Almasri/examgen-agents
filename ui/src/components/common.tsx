import { useState, type ReactNode } from "react";
import { AGENTS, MESSAGE_TYPES, NODE_KINDS } from "../meta";
import type { AgentName, MessageType, NodeKind } from "../types";

export function AgentChip({ agent, compact = false }: { agent: AgentName; compact?: boolean }) {
  const meta = AGENTS[agent];
  return (
    <span className="chip" style={{ color: meta.color, borderColor: `${meta.color}55`, background: `${meta.color}10` }}>
      <span className="dot" style={{ background: meta.color }} />
      {compact ? meta.label.split(" ").pop() : meta.label}
    </span>
  );
}

export function MessageBadge({ type, toolCalls = 0 }: { type: MessageType; toolCalls?: number }) {
  const meta = MESSAGE_TYPES[type];
  const suffix = type === "AIMessage" ? (toolCalls ? " · tool calls" : " · final") : "";
  return (
    <span className="badge" style={{ background: meta.color }}>
      {type}
      {suffix}
    </span>
  );
}

export function KindTag({ kind }: { kind: NodeKind }) {
  return <span className={`kind kind-${kind}`}>{NODE_KINDS[kind]}</span>;
}

export function Section({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="section">
      <header className="section-head">
        <h3>{title}</h3>
        {aside}
      </header>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Mono({ children, title }: { children: ReactNode; title?: string }) {
  return (
    <code className="mono" title={title}>
      {children}
    </code>
  );
}

export function Collapsible({ text, lines = 8 }: { text: string; lines?: number }) {
  const [open, setOpen] = useState(false);
  const long = text.split("\n").length > lines || text.length > lines * 110;
  return (
    <div className="collapsible">
      <pre className={`text ${open || !long ? "" : "clamped"}`} style={{ ["--lines" as string]: lines }}>
        {text || <span className="muted">(empty)</span>}
      </pre>
      {long && (
        <button className="link" onClick={() => setOpen(!open)}>
          {open ? "Show less" : `Show all (${text.length.toLocaleString()} chars)`}
        </button>
      )}
    </div>
  );
}

function JsonNode({ name, value, depth, open }: { name?: string; value: unknown; depth: number; open: number }) {
  const [expanded, setExpanded] = useState(depth < open);
  const label = name !== undefined ? <span className="j-key">{name}: </span> : null;
  if (value === null || typeof value !== "object") {
    const cls = value === null ? "j-null" : typeof value === "string" ? "j-str" : typeof value === "number" ? "j-num" : "j-bool";
    const shown = typeof value === "string" ? JSON.stringify(value) : String(value);
    return (
      <div className="j-row">
        {label}
        <span className={cls}>{shown}</span>
      </div>
    );
  }
  const entries = Array.isArray(value) ? value.map((v, i) => [String(i), v] as const) : Object.entries(value);
  const brackets = Array.isArray(value) ? ["[", "]"] : ["{", "}"];
  const summary = Array.isArray(value) ? `${entries.length} items` : `${entries.length} keys`;
  return (
    <div className="j-row">
      <button className="j-toggle" onClick={() => setExpanded(!expanded)}>
        {expanded ? "▾" : "▸"}
      </button>
      {label}
      {expanded ? (
        <>
          <span className="j-punct">{brackets[0]}</span>
          <div className="j-children">
            {entries.map(([k, v]) => (
              <JsonNode key={k} name={Array.isArray(value) ? undefined : k} value={v} depth={depth + 1} open={open} />
            ))}
          </div>
          <span className="j-punct">{brackets[1]}</span>
        </>
      ) : (
        <button className="j-summary" onClick={() => setExpanded(true)}>
          {brackets[0]} {summary} {brackets[1]}
        </button>
      )}
    </div>
  );
}

export function JsonView({ value, open = 2 }: { value: unknown; open?: number }) {
  return (
    <div className="json">
      <JsonNode value={value} depth={0} open={open} />
    </div>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="stat" title={hint}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}
