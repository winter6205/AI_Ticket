import {
  parseSseEvent,
  SseParser,
  type ReanalysisSseEvent,
} from "./sseStream";
import { AMBIGUOUS_TRANSPORT_ERROR_NAME } from "./types";
import type {
  AdminTicketDetail,
  AdminTicketFilters,
  AdminTicketListResponse,
  AuthSession,
  CreateTicketPayload,
  CreateTicketResult,
  Department,
  EmailVerificationResult,
  PatchTicketPayload,
  PublicConfig,
  PublicTicketView,
  RetryNotificationPayload,
  VerificationResendResult,
} from "./types";

const AMBIGUOUS_GATEWAY_STATUSES = new Set([502, 503, 504]);

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export class AmbiguousTransportError extends Error {
  readonly status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = AMBIGUOUS_TRANSPORT_ERROR_NAME;
    this.status = status;
  }
}

export function generateSubmissionId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function extractErrorDetail(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  const record = payload as Record<string, unknown>;
  const detail = record.detail;
  if (typeof detail === "string" && detail.trim().length > 0) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== "object") {
          return null;
        }
        const entry = item as Record<string, unknown>;
        const loc = Array.isArray(entry.loc) ? entry.loc.slice(1).join(".") : "";
        const msg = typeof entry.msg === "string" ? entry.msg : "";
        return loc && msg ? `${loc}: ${msg}` : msg || null;
      })
      .filter((msg): msg is string => Boolean(msg));
    if (messages.length > 0) {
      return messages.join("；");
    }
  }
  return fallback;
}

async function parseJsonSafe(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    // EXIT: Non-JSON proxy/server error body falls back to status text handling.
    return null;
  }
}

async function requestJson<T>(
  input: string,
  init?: RequestInit,
  options?: { treatGatewayErrorsAsAmbiguous?: boolean },
): Promise<{ status: number; data: T }> {
  let response: Response;
  try {
    response = await fetch(input, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
    });
  } catch {
    if (options?.treatGatewayErrorsAsAmbiguous) {
      throw new AmbiguousTransportError(
        "网络连接中断或响应超时，工单可能已受理。请保留当前提交凭证后重试，避免重复建单。",
      );
    }
    throw new ApiError(0, "网络请求失败，请检查服务连接后重试。");
  }

  if (options?.treatGatewayErrorsAsAmbiguous && AMBIGUOUS_GATEWAY_STATUSES.has(response.status)) {
    throw new AmbiguousTransportError(
      `服务网关返回 ${response.status}，提交结果暂未确认。请使用原凭证重试以安全恢复回执。`,
      response.status,
    );
  }

  const body = await parseJsonSafe(response);
  if (!response.ok) {
    const fallback = `请求失败（HTTP ${response.status}）`;
    throw new ApiError(response.status, extractErrorDetail(body, fallback));
  }

  return { status: response.status, data: body as T };
}

export async function createPublicTicket(
  payload: CreateTicketPayload,
): Promise<CreateTicketResult> {
  const { status, data } = await requestJson<PublicTicketView>(
    "/api/public/tickets",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { treatGatewayErrorsAsAmbiguous: true },
  );
  return {
    ticket: data,
    replayed: status === 200,
  };
}

export async function lookupPublicTicket(
  ticketNo: string,
  email: string,
): Promise<PublicTicketView> {
  const params = new URLSearchParams({
    ticket_no: ticketNo.trim(),
    email: email.trim(),
  });
  const { data } = await requestJson<PublicTicketView>(
    `/api/public/tickets/lookup?${params.toString()}`,
    { method: "GET" },
  );
  return data;
}

export async function fetchDepartments(): Promise<Department[]> {
  const { data } = await requestJson<Department[]>("/api/admin/departments", {
    method: "GET",
  });
  return data;
}

export async function fetchAdminTickets(
  filters: AdminTicketFilters,
): Promise<AdminTicketListResponse> {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.priority) params.set("priority", filters.priority);
  if (filters.department_id) params.set("department_id", filters.department_id);
  if (filters.analysis_status) params.set("analysis_status", filters.analysis_status);
  if (filters.q && filters.q.trim()) params.set("q", filters.q.trim());

  const query = params.toString();
  const url = query ? `/api/admin/tickets?${query}` : "/api/admin/tickets";
  const { data } = await requestJson<AdminTicketListResponse>(url, {
    method: "GET",
  });
  return data;
}

export async function fetchAdminTicketDetail(
  ticketNo: string,
): Promise<AdminTicketDetail> {
  const { data } = await requestJson<AdminTicketDetail>(
    `/api/admin/tickets/${encodeURIComponent(ticketNo)}`,
    { method: "GET" },
  );
  return data;
}

export async function patchAdminTicket(
  ticketNo: string,
  payload: PatchTicketPayload,
): Promise<AdminTicketDetail> {
  const { data } = await requestJson<AdminTicketDetail>(
    `/api/admin/tickets/${encodeURIComponent(ticketNo)}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function reanalyzeAdminTicket(
  ticketNo: string,
): Promise<AdminTicketDetail> {
  const { data } = await requestJson<AdminTicketDetail>(
    `/api/admin/tickets/${encodeURIComponent(ticketNo)}/reanalyze`,
    {
      method: "POST",
      body: JSON.stringify({}),
    },
  );
  return data;
}

export interface StreamReanalyzeHandlers {
  onEvent: (event: ReanalysisSseEvent) => void;
  signal?: AbortSignal;
}

/**
 * Stream live reanalysis SSE events for an admin ticket while preserving HTTP error status codes.
 */
export async function streamReanalyzeTicket(
  ticketNo: string,
  handlers: StreamReanalyzeHandlers,
): Promise<{ sawTerminalEvent: boolean }> {
  let response: Response;
  try {
    response = await fetch(
      `/api/admin/tickets/${encodeURIComponent(ticketNo)}/reanalyze/stream`,
      {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "text/event-stream",
        },
        cache: "no-store",
        signal: handlers.signal,
      },
    );
  } catch (err) {
    if (
      handlers.signal?.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      throw err;
    }
    // EXIT: Network failure before receiving SSE response headers maps to ApiError(0).
    throw new ApiError(0, "实时分析连接失败，请检查服务连接后重试。");
  }

  if (!response.ok) {
    const body = await parseJsonSafe(response);
    const fallback = `请求失败（HTTP ${response.status}）`;
    throw new ApiError(response.status, extractErrorDetail(body, fallback));
  }

  if (!response.body) {
    // EXIT: HTTP 200 SSE response missing a readable body stream.
    throw new ApiError(502, "实时分析流响应体不可读。");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  let sawTerminalEvent = false;

  const dispatchFrames = (frames: ReturnType<SseParser["feed"]>) => {
    for (const frame of frames) {
      const parsed = parseSseEvent(frame);
      if (!parsed) {
        continue;
      }
      if (parsed.event === "completed" || parsed.event === "failed") {
        sawTerminalEvent = true;
      }
      handlers.onEvent(parsed);
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      dispatchFrames(parser.feed(decoder.decode(value, { stream: true })));
    }
    const tail = decoder.decode();
    if (tail) {
      dispatchFrames(parser.feed(tail));
    }
    dispatchFrames(parser.flush());
  } catch (err) {
    if (
      handlers.signal?.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      throw err;
    }
    // EXIT: Mid-stream transport read failure maps to ApiError(0) for caller reconciliation.
    throw new ApiError(0, "实时分析流连接中断，请刷新确认最新工单状态。");
  } finally {
    reader.releaseLock();
  }

  return { sawTerminalEvent };
}

export async function retryTicketNotification(
  ticketNo: string,
  payload: RetryNotificationPayload,
): Promise<AdminTicketDetail> {
  const { data } = await requestJson<AdminTicketDetail>(
    `/api/admin/tickets/${encodeURIComponent(ticketNo)}/notifications/retry`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const { data } = await requestJson<PublicConfig>("/api/config", {
    method: "GET",
  });
  return data;
}

export async function fetchAuthSession(): Promise<AuthSession> {
  const { data } = await requestJson<AuthSession>("/api/auth/session", {
    method: "GET",
  });
  return data;
}

export async function logoutStaff(): Promise<void> {
  await requestJson<null>("/api/auth/logout", { method: "POST" });
}

export async function verifyEmailToken(
  token: string,
): Promise<EmailVerificationResult> {
  const { data } = await requestJson<EmailVerificationResult>(
    "/api/public/tickets/verify-email",
    {
      method: "POST",
      body: JSON.stringify({ token }),
    },
  );
  return data;
}

export async function resendVerification(
  ticketNo: string,
  email: string,
): Promise<VerificationResendResult> {
  const { data } = await requestJson<VerificationResendResult>(
    "/api/public/tickets/verification/resend",
    {
      method: "POST",
      body: JSON.stringify({ ticket_no: ticketNo.trim(), email: email.trim() }),
    },
  );
  return data;
}
