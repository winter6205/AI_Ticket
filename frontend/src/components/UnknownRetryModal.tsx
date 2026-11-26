"use client";

import { AlertTriangle, Loader2, X } from "lucide-react";

interface UnknownRetryModalProps {
  open: boolean;
  attemptId: number | null;
  isSubmitting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function UnknownRetryModal({
  open,
  attemptId,
  isSubmitting,
  onCancel,
  onConfirm,
}: UnknownRetryModalProps) {
  if (!open) {
    return null;
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="unknown-retry-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink-primary/35 p-4 backdrop-blur-[2px]"
    >
      <div className="editorial-card w-full max-w-md p-6 shadow-lift">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5 text-[#8B641E]">
            <span className="flex h-9 w-9 items-center justify-center rounded-full border border-[#EADAB7] bg-[#FAF4E6]">
              <AlertTriangle className="h-5 w-5" />
            </span>
            <h3
              id="unknown-retry-title"
              className="text-base font-semibold text-ink-primary"
            >
              确认重试未知状态的通知？
            </h3>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            aria-label="关闭弹窗"
            className="rounded-lg p-1 text-ink-muted hover:bg-stonewash hover:text-ink-primary"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-2.5 text-sm leading-relaxed text-ink-secondary">
          <p>
            当前紧急通知处于{" "}
            <strong className="font-medium text-[#8B641E]">UNKNOWN（状态未知）</strong>
            ，通常由网络超时或发送中断导致。下游飞书接收端
            <strong className="font-medium text-ink-primary">
              可能已经收到该条消息
            </strong>
            。
          </p>
          <p className="rounded-lg border border-[#EADAB7] bg-[#FAF4E6]/70 px-3.5 py-2.5 text-xs text-[#8B641E]">
            请在点击确认前，先核对飞书接收端（或仿真网关历史记录），确认确实未收到后再发起本次人工单次补发。
          </p>
          {attemptId != null && (
            <p className="font-mono text-xs text-ink-muted tabular-nums">
              待核验尝试 ID：#{attemptId}
            </p>
          )}
        </div>

        <div className="mt-6 flex justify-end gap-2.5 border-t border-hairline pt-4">
          <button
            type="button"
            onClick={onCancel}
            disabled={isSubmitting}
            className="btn-secondary"
          >
            取消，先去核对
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={isSubmitting}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#8B641E] px-4 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-55"
          >
            {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" />}
            <span>已核对未送达，确认重发</span>
          </button>
        </div>
      </div>
    </div>
  );
}
