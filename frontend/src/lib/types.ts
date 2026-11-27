export type TicketStatus = "待处理" | "处理中" | "已解决";
export type TicketPriority = "高" | "中" | "低";
export type AnalysisStatus = "PENDING" | "SUCCEEDED" | "FAILED";
export type NotificationStatus = "NONE" | "SENDING" | "SENT" | "FAILED" | "UNKNOWN";
export type OrderSource = "NONE" | "FIELD" | "BODY" | "CONFIRMED" | "AMBIGUOUS";

export type AuthMode = "demo" | "enterprise";
export type StaffRole = "operator" | "customer";

/** Shared error-name marker so callers can classify ambiguous intake outcomes. */
export const AMBIGUOUS_TRANSPORT_ERROR_NAME = "AmbiguousTransportError";

export interface AuthSession {
  auth_mode: AuthMode;
  authenticated: boolean;
  role: StaffRole | null;
  email: string | null;
  display_name: string | null;
}

export interface PublicConfig {
  auth_mode: AuthMode;
}

export type EmailVerificationStatus = "verified" | "already_verified";

export interface EmailVerificationResult {
  status: EmailVerificationStatus;
}

export type VerificationResendStatus = "sent" | "already_verified";

export interface VerificationResendResult {
  status: VerificationResendStatus;
}

export interface PublicTicketView {
  ticket_no: string;
  customer_name: string;
  description: string;
  order_id: string | null;
  status: TicketStatus;
  public_reply: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateTicketPayload {
  submission_id: string;
  customer_name: string;
  customer_email: string;
  description: string;
  order_id?: string | null;
  confirmed_order_id?: string | null;
}

export interface CreateTicketResult {
  ticket: PublicTicketView;
  replayed: boolean;
}

export interface Department {
  id: string;
  name: string;
  default_assignee: string;
  ai_category_key: string;
}

export interface AdminTicketKpi {
  total: number;
  pending: number;
  high_priority: number;
  total_tokens: number;
  estimated_cost: number;
  unknown_usage_runs: number;
  unknown_cost_runs: number;
}

export interface AdminTicketListItem {
  ticket_no: string;
  customer_name: string;
  customer_email: string;
  description: string;
  submitted_order_id: string | null;
  effective_order_id: string | null;
  order_source: OrderSource | null;
  status: TicketStatus;
  ai_category: string | null;
  ai_priority: TicketPriority | null;
  ai_summary: string | null;
  analysis_status: AnalysisStatus;
  analysis_error: string | null;
  department_id: string | null;
  department_name: string | null;
  assignee_name: string | null;
  notification_status: NotificationStatus;
  created_at: string;
  updated_at: string;
}

export interface AdminTicketListResponse {
  kpi: AdminTicketKpi;
  items: AdminTicketListItem[];
}

export interface ToolCall {
  id: number;
  seq_no: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
  latency_ms: number | null;
  created_at: string;
}

export interface AnalysisRun {
  id: number;
  run_no: number;
  trigger_type: string;
  status: string;
  model_name: string | null;
  category: string | null;
  priority: TicketPriority | null;
  summary: string | null;
  suggestion: string | null;
  error_message: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
  latency_ms: number | null;
  created_at: string;
  tool_calls: ToolCall[];
}

export interface NotificationAttempt {
  id: number;
  event_type: string;
  trigger_type: string;
  destination_id: string | null;
  payload_text: string;
  status: NotificationStatus;
  http_status: number | null;
  error_message: string | null;
  latency_ms: number | null;
  created_at: string;
}

export interface TicketEvent {
  id: number;
  event_type: string;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AdminTicketDetail extends AdminTicketListItem {
  verified_email: string | null;
  email_verified_at: string | null;
  order_candidates: string[];
  ai_suggestion: string | null;
  latest_run_id: number | null;
  assignee_overridden: boolean;
  notification_error: string | null;
  current_notification_attempt_id: number | null;
  public_reply: string | null;
  public_reply_at: string | null;
  analysis_runs: AnalysisRun[];
  notification_attempts: NotificationAttempt[];
  ticket_events: TicketEvent[];
}

export interface AdminTicketFilters {
  status?: string;
  priority?: string;
  department_id?: string;
  analysis_status?: string;
  q?: string;
}

export interface PatchTicketPayload {
  status?: TicketStatus;
  department_id?: string | null;
  assignee_name?: string | null;
  public_reply?: string | null;
}

export interface RetryNotificationPayload {
  confirm_unknown?: boolean;
  expected_attempt_id?: number | null;
}
