import { formatArgs, tryParseJson } from "../derive";
import { MESSAGE_TYPES } from "../meta";
import type { Message } from "../types";
import { Collapsible, JsonView, MessageBadge, Mono } from "./common";

interface Props {
  message: Message;
  meta?: string;
  highlight?: string | null;
  onHoverCall?: (id: string | null) => void;
}

export function MessageCard({ message, meta, highlight, onHoverCall }: Props) {
  const color = MESSAGE_TYPES[message.type].color;
  const parsed = message.type === "ToolMessage" ? tryParseJson(message.content) : undefined;
  const linked = highlight && (message.toolCallId === highlight || message.toolCalls.some((c) => c.id === highlight));
  return (
    <div className={`message ${linked ? "linked" : ""}`} style={{ borderLeftColor: color }}>
      <div className="message-head">
        <MessageBadge type={message.type} toolCalls={message.toolCalls.length} />
        {message.type === "ToolMessage" && (
          <span className="message-meta">
            result of <b>{message.toolName}</b> for call <Mono>{message.toolCallId}</Mono>
            <span className={`status status-${message.status ?? "success"}`}>{message.status ?? "success"}</span>
          </span>
        )}
        {meta && <span className="message-meta right">{meta}</span>}
      </div>
      {message.content && (parsed !== undefined ? <JsonView value={parsed} open={1} /> : <Collapsible text={message.content} lines={6} />)}
      {message.toolCalls.length > 0 && (
        <div className="calls">
          {message.toolCalls.map((call) => (
            <div
              key={call.id}
              className={`call ${highlight === call.id ? "linked" : ""}`}
              onMouseEnter={() => onHoverCall?.(call.id)}
              onMouseLeave={() => onHoverCall?.(null)}
            >
              <span className="call-name">{call.name}</span>
              <span className="call-args">({formatArgs(call.args, 140)})</span>
              <Mono>id {call.id}</Mono>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
