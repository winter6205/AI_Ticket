import type { OrderSource } from "./types";

/**
 * Format ISO timestamps into calm, tabular local display strings.
 */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatShortDateTime(iso: string | null | undefined): string {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  return new Intl.NumberFormat("en-US").format(value);
}

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  if (value === 0) {
    return "$0.0000";
  }
  if (value < 0.01) {
    return `$${value.toFixed(6)}`;
  }
  return `$${value.toFixed(4)}`;
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) {
    return "—";
  }
  if (ms < 1000) {
    return `${ms} ms`;
  }
  return `${(ms / 1000).toFixed(2)} s`;
}

export function truncateSummary(text: string, maxChars = 50): string {
  const cleaned = text.trim().replace(/\s+/g, " ");
  if (cleaned.length <= maxChars) {
    return cleaned;
  }
  return `${cleaned.slice(0, maxChars)}…`;
}

export function formatOrderSource(
  source: OrderSource | string | null | undefined,
): string {
  switch (source) {
    case "FIELD":
      return "表单直接填写";
    case "CONFIRMED":
      return "客户冲突确认";
    case "BODY":
      return "正文自动识别";
    case "AMBIGUOUS":
      return "多单号待澄清";
    case "NONE":
    case null:
    case undefined:
      return "无订单号";
    default:
      return source;
  }
}

export function formatEventType(eventType: string): string {
  const labels: Record<string, string> = {
    TICKET_CREATED: "工单创建",
    ANALYSIS_SUCCEEDED: "AI 分析完成",
    ANALYSIS_FAILED: "AI 分析失败",
    STATUS_CHANGED: "处理状态变更",
    ASSIGNEE_CHANGED: "部门/负责人调整",
    DEPARTMENT_CHANGED: "部门调整",
    PUBLIC_REPLY_UPDATED: "公开回复更新",
    NOTIFICATION_SENT: "紧急通知已送达",
    NOTIFICATION_FAILED: "紧急通知发送失败",
    NOTIFICATION_UNKNOWN: "紧急通知状态未知",
    NOTIFICATION_RETRIED: "人工重试通知",
    NOTIFICATION_RETRY_REQUESTED: "人工重试通知",
    ANALYSIS_REQUESTED: "触发重新分析",
  };
  return labels[eventType] ?? eventType;
}
