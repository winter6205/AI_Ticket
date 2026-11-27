"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  BellRing,
  CheckCircle2,
  Inbox,
  Loader2,
  Lock,
  MessageSquareWarning,
  RefreshCw,
} from "lucide-react";
import { NotificationBadge } from "@/components/Badges";
import { formatDateTime } from "@/lib/format";
import type { AdminTicketDetail, AuthMode } from "@/lib/types";
import type { ReceiverMessage } from "@/lib/walkthrough";

export interface FeishuAlertPanelProps {
  detail: AdminTicketDetail;
  mode: AuthMode | null;
  canRetry: boolean;
  isRetrying: boolean;
  onClickRetry: () => void;
  refreshToken: number;
  onReceiverCountChange?: (count: number | null) => void;
}

type ReceiverState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "available"; count: number; messages: ReceiverMessage[] }
  | { status: "unavailable" };

interface ParsedAlertMessage {
  title: string;
  fields: Array<{ label: string | null; value: string }>;
}

function parseAlertLines(text: string): ParsedAlertMessage {
  const lines = text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  if (lines.length === 0) {
    return { title: "飞书高优工单告警", fields: [] };
  }
  const [firstLine, ...restLines] = lines;
  const hasHeaderTitle =
    firstLine.startsWith("【") || !firstLine.includes("：");
  const title = hasHeaderTitle ? firstLine : "飞书高优工单告警";
  const bodyLines = hasHeaderTitle ? restLines : lines;

  const fields = bodyLines.map((line) => {
    const sepIndex = line.indexOf("：");
    if (sepIndex > 0 && sepIndex < 16) {
      return {
        label: line.slice(0, sepIndex),
        value: line.slice(sepIndex + 1).trim(),
      };
    }
    return { label: null, value: line };
  });

  return { title, fields };
}

/**
 * High-priority notification controls plus demo-only simulated Feishu inbox.
 */
export function FeishuAlertPanel({
  detail,
  mode,
  canRetry,
  isRetrying,
  onClickRetry,
  refreshToken,
  onReceiverCountChange,
}: FeishuAlertPanelProps) {
  const [receiverState, setReceiverState] = useState<ReceiverState>({
    status: "idle",
  });
  const [isRefreshingInbox, setIsRefreshingInbox] = useState(false);

  const requestSeqRef = useRef(0);
  const countCallbackRef = useRef(onReceiverCountChange);
  countCallbackRef.current = onReceiverCountChange;

  const loadSimulatedInbox = useCallback(
    async (ticketNo: string, isManual: boolean) => {
      const requestSeq = requestSeqRef.current + 1;
      requestSeqRef.current = requestSeq;

      if (isManual) {
        setIsRefreshingInbox(true);
      } else {
        setReceiverState((prev) =>
          prev.status === "available" ? prev : { status: "loading" },
        );
      }

      try {
        const response = await fetch(
          `/receiver/${encodeURIComponent(ticketNo)}`,
          { cache: "no-store" },
        );
        if (requestSeqRef.current !== requestSeq) {
          return;
        }
        if (!response.ok) {
          setReceiverState({ status: "unavailable" });
          countCallbackRef.current?.(null);
          return;
        }
        const payload = (await response.json()) as {
          status?: string;
          count?: number;
          messages?: ReceiverMessage[];
        };
        if (requestSeqRef.current !== requestSeq) {
          return;
        }
        if (payload.status !== "available" || !Array.isArray(payload.messages)) {
          setReceiverState({ status: "unavailable" });
          countCallbackRef.current?.(null);
          return;
        }
        const count =
          typeof payload.count === "number"
            ? payload.count
            : payload.messages.length;
        setReceiverState({
          status: "available",
          count,
          messages: payload.messages,
        });
        countCallbackRef.current?.(count);
      } catch {
        // EXIT: Receiver unavailability is isolated from backend notification status; manual refresh retries.
        if (requestSeqRef.current === requestSeq) {
          setReceiverState({ status: "unavailable" });
          countCallbackRef.current?.(null);
        }
      } finally {
        if (requestSeqRef.current === requestSeq) {
          setIsRefreshingInbox(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    if (mode !== "demo") {
      requestSeqRef.current += 1;
      setReceiverState({ status: "idle" });
      countCallbackRef.current?.(null);
      return;
    }

    loadSimulatedInbox(detail.ticket_no, false);

    return () => {
      requestSeqRef.current += 1;
    };
  }, [
    mode,
    detail.ticket_no,
    detail.notification_status,
    detail.notification_attempts.length,
    refreshToken,
    loadSimulatedInbox,
  ]);

  return (
    <section aria-label="紧急通知控制" className="editorial-card p-6">
      <div className="flex items-center justify-between border-b border-hairline pb-3">
        <div className="flex items-center gap-2">
          <BellRing className="h-4 w-4 text-celadon" />
          <h2 className="text-base font-semibold text-ink-primary">
            高优告警投递控制
          </h2>
        </div>
        <NotificationBadge status={detail.notification_status} />
      </div>

      <div className="mt-4 space-y-3 text-xs leading-relaxed text-ink-secondary">
        {detail.notification_error && (
          <div className="rounded-lg border border-[#EED0CB] bg-[#FBF0EE] px-3 py-2 text-[#9B3B33]">
            最近报错：{detail.notification_error}
          </div>
        )}

        {detail.notification_status === "SENT" ? (
          <div className="flex items-center gap-2 rounded-lg border border-[#CBE0D5] bg-[#EDF4F0] px-3.5 py-2.5 font-medium text-[#3B6757]">
            <Lock className="h-3.5 w-3.5 shrink-0" />
            <span>已确认送达，已永久锁定（系统严格禁止重复发送）。</span>
          </div>
        ) : (
          <p>
            {detail.ai_priority !== "高"
              ? "当前工单非高优先级，不触发紧急告警重发。"
              : detail.notification_status === "UNKNOWN"
                ? "状态未知：请先核对飞书接收端是否已收到该消息，再决定是否手动单次补发。"
                : detail.notification_status === "FAILED"
                  ? "已明确未送达（FAILED），可点击下方按钮发起单次人工重发。"
                  : "当前通知状态不支持手动重试。"}
          </p>
        )}

        <button
          type="button"
          onClick={onClickRetry}
          disabled={!canRetry || isRetrying}
          className="btn-secondary w-full"
        >
          {isRetrying ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>正在发送…</span>
            </>
          ) : (
            <>
              <BellRing className="h-4 w-4" />
              <span>
                {detail.notification_status === "UNKNOWN"
                  ? "核对后重试通知"
                  : "手动重试通知"}
              </span>
            </>
          )}
        </button>
      </div>

      {mode === "demo" && (
        <div className="mt-5 border-t border-hairline pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <Inbox className="h-3.5 w-3.5 text-celadon" />
              <span className="text-xs font-semibold text-ink-primary">
                模拟飞书收件箱
              </span>
              {receiverState.status === "available" && (
                <span className="rounded-full border border-hairline bg-porcelain px-2 py-0.5 font-mono text-[11px] text-ink-secondary tabular-nums">
                  {receiverState.count} 条
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={() => loadSimulatedInbox(detail.ticket_no, true)}
              disabled={isRefreshingInbox}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2.5 py-1 text-[11px] font-medium text-ink-secondary transition-colors hover:bg-stonewash hover:text-ink-primary disabled:opacity-55"
            >
              <RefreshCw
                className={`h-3 w-3 ${isRefreshingInbox ? "animate-spin" : ""}`}
              />
              <span>刷新模拟收件箱</span>
            </button>
          </div>

          <div className="mt-3">
            {receiverState.status === "loading" ||
            receiverState.status === "idle" ? (
              <div className="flex items-center gap-2 rounded-lg border border-hairline bg-porcelain px-3 py-2.5 text-xs text-ink-muted">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-celadon" />
                <span>正在同步模拟飞书接收端记录…</span>
              </div>
            ) : receiverState.status === "unavailable" ? (
              <div
                role="status"
                className="flex items-start gap-2 rounded-lg border border-hairline bg-porcelain px-3 py-2.5 text-xs leading-relaxed text-ink-secondary"
              >
                <MessageSquareWarning className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-muted" />
                <span>
                  模拟飞书接收端当前不可用，不影响上方后端投递状态判断
                </span>
              </div>
            ) : receiverState.count === 0 ? (
              <div className="rounded-lg border border-dashed border-hairline bg-porcelain/70 px-3.5 py-3 text-xs text-ink-muted">
                本次运行模拟飞书收件箱暂未收到该工单告警
              </div>
            ) : (
              <div className="space-y-2.5">
                {receiverState.messages.map((msg) => {
                  const parsed = parseAlertLines(msg.text);
                  return (
                    <article
                      key={msg.id}
                      aria-label={`模拟飞书告警 #${msg.id}`}
                      className="overflow-hidden rounded-xl border border-[#D4DFEC] border-l-4 border-l-[#3370FF] bg-white shadow-card"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline/80 bg-[#F4F7FC] px-3.5 py-2">
                        <div className="flex items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5 text-[#3370FF]" />
                          <span className="text-xs font-semibold text-ink-primary">
                            {parsed.title}
                          </span>
                        </div>
                        <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                          {formatDateTime(msg.received_at)}
                        </span>
                      </div>

                      <div className="space-y-1.5 px-3.5 py-2.5 text-xs">
                        {parsed.fields.map((field, index) => (
                          <div
                            key={`${msg.id}-line-${index}`}
                            className="flex items-start gap-2 leading-relaxed"
                          >
                            {field.label ? (
                              <>
                                <span className="shrink-0 text-ink-muted">
                                  {field.label}：
                                </span>
                                <span className="min-w-0 break-words font-medium text-ink-primary">
                                  {field.value}
                                </span>
                              </>
                            ) : (
                              <span className="break-words text-ink-secondary">
                                {field.value}
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
