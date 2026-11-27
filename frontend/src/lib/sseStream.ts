/**
 * Incremental Server-Sent Events (SSE) frame parser and typed reanalysis event decoder.
 */
import type {
  AdminTicketDetail,
  NotificationStatus,
  OrderSource,
  TicketPriority,
} from "./types.ts";

export interface SseFrame {
  event: string;
  data: string;
  id?: string;
}

export interface OrderResolvedEventData {
  ticket_no: string;
  run_id: number;
  run_no: number;
  submitted_order_id: string | null;
  effective_order_id: string | null;
  order_source: OrderSource | string;
  order_candidates: string[];
  status: "resolved" | "ambiguous" | "none";
}

export interface LlmStartedEventData {
  iteration: number;
  model_name: string;
}

export interface ToolCalledEventData {
  seq_no: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: "ok" | "not_found" | "denied";
  latency_ms: number;
  summary: string;
  result: Record<string, unknown>;
}

export interface ValidationCompletedEventData {
  valid: boolean;
  issues: string[];
  category?: string | null;
  priority?: TicketPriority | null;
  summary: string;
}

export interface RoutingAppliedEventData {
  priority: TicketPriority | null;
  category: string | null;
  department_id: string | null;
  assigned_department: string;
  assigned_owner: string;
  assignee_overridden: boolean;
}

export interface NotificationEvaluatedEventData {
  notification_status: NotificationStatus;
  attempt_id: number | null;
  attempted: boolean;
  reason: string;
  http_status: number | null;
  error_message: string | null;
  latency_ms: number | null;
}

export interface ReanalysisCompletedEventData {
  detail: AdminTicketDetail;
}

export interface ReanalysisFailedEventData {
  error_message: string;
  detail: AdminTicketDetail;
}

export type ReanalysisSseEvent =
  | { event: "order_resolved"; data: OrderResolvedEventData }
  | { event: "llm_started"; data: LlmStartedEventData }
  | { event: "tool_called"; data: ToolCalledEventData }
  | { event: "validation_completed"; data: ValidationCompletedEventData }
  | { event: "routing_applied"; data: RoutingAppliedEventData }
  | { event: "notification_evaluated"; data: NotificationEvaluatedEventData }
  | { event: "completed"; data: ReanalysisCompletedEventData }
  | { event: "failed"; data: ReanalysisFailedEventData };

const KNOWN_REANALYSIS_EVENTS = new Set<ReanalysisSseEvent["event"]>([
  "order_resolved",
  "llm_started",
  "tool_called",
  "validation_completed",
  "routing_applied",
  "notification_evaluated",
  "completed",
  "failed",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Stateful SSE parser safe across arbitrary UTF-8 and CRLF chunk splits.
 */
export class SseParser {
  private lineBuffer = "";
  private pendingCr = false;
  private eventName = "";
  private dataLines: string[] = [];
  private hasData = false;
  private lastEventId: string | undefined;

  feed(chunk: string): SseFrame[] {
    const frames: SseFrame[] = [];
    for (let i = 0; i < chunk.length; i += 1) {
      const ch = chunk[i];
      if (this.pendingCr) {
        this.pendingCr = false;
        if (ch === "\n") {
          continue;
        }
      }
      if (ch === "\r") {
        this.pendingCr = true;
        this.consumeLine(this.lineBuffer, frames);
        this.lineBuffer = "";
        continue;
      }
      if (ch === "\n") {
        this.consumeLine(this.lineBuffer, frames);
        this.lineBuffer = "";
        continue;
      }
      this.lineBuffer += ch;
    }
    return frames;
  }

  flush(): SseFrame[] {
    const frames: SseFrame[] = [];
    this.pendingCr = false;
    if (this.lineBuffer.length > 0) {
      this.consumeLine(this.lineBuffer, frames);
      this.lineBuffer = "";
    }
    this.dispatchFrame(frames);
    return frames;
  }

  private consumeLine(line: string, frames: SseFrame[]): void {
    if (line === "") {
      this.dispatchFrame(frames);
      return;
    }
    if (line.startsWith(":")) {
      return;
    }
    const colonIndex = line.indexOf(":");
    const field = colonIndex === -1 ? line : line.slice(0, colonIndex);
    let value = colonIndex === -1 ? "" : line.slice(colonIndex + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }

    if (field === "event") {
      this.eventName = value;
    } else if (field === "data") {
      this.dataLines.push(value);
      this.hasData = true;
    } else if (field === "id" && !value.includes("\0")) {
      this.lastEventId = value;
    }
  }

  private dispatchFrame(frames: SseFrame[]): void {
    if (!this.hasData) {
      this.eventName = "";
      return;
    }
    frames.push({
      event: this.eventName || "message",
      data: this.dataLines.join("\n"),
      ...(this.lastEventId !== undefined ? { id: this.lastEventId } : {}),
    });
    this.eventName = "";
    this.dataLines = [];
    this.hasData = false;
  }
}

export function parseSseChunks(chunks: Iterable<string>): SseFrame[] {
  const parser = new SseParser();
  const frames: SseFrame[] = [];
  for (const chunk of chunks) {
    frames.push(...parser.feed(chunk));
  }
  frames.push(...parser.flush());
  return frames;
}

/**
 * Decode a raw SSE frame into a typed reanalysis event, or return null if ignored.
 */
export function parseSseEvent(frame: SseFrame): ReanalysisSseEvent | null {
  if (!KNOWN_REANALYSIS_EVENTS.has(frame.event as ReanalysisSseEvent["event"])) {
    // EXIT: Ignore unknown SSE event names (such as keepalive pings) without interrupting stream.
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(frame.data);
  } catch {
    // EXIT: Ignore frames with truncated or invalid JSON payloads cleanly.
    return null;
  }
  if (!isRecord(parsed)) {
    // EXIT: Non-object SSE JSON payloads cannot represent typed reanalysis events.
    return null;
  }
  if (
    (frame.event === "completed" || frame.event === "failed") &&
    !isRecord(parsed.detail)
  ) {
    // EXIT: Terminal events require a valid detail object to reconcile page state.
    return null;
  }
  return {
    event: frame.event,
    data: parsed,
  } as unknown as ReanalysisSseEvent;
}

export function parseReanalysisEventsFromChunks(
  chunks: Iterable<string>,
): ReanalysisSseEvent[] {
  const events: ReanalysisSseEvent[] = [];
  for (const frame of parseSseChunks(chunks)) {
    const parsed = parseSseEvent(frame);
    if (parsed) {
      events.push(parsed);
    }
  }
  return events;
}
