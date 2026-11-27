"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Loader2,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  WifiOff,
} from "lucide-react";
import { useAuthSession } from "@/components/AuthSessionProvider";
import type { SimulatorMode } from "@/lib/receiver";

interface SimulatorModeResponse {
  status?: string;
  mode?: unknown;
}

interface ModeOption {
  value: SimulatorMode;
  title: string;
  description: string;
  activeClass: string;
}

const MODE_OPTIONS: ModeOption[] = [
  {
    value: "ok",
    title: "ok · 正常送达",
    description: "网关立即返回 200 成功并保存仿真告警记录。",
    activeClass: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757] ring-1 ring-[#B7CCC4]",
  },
  {
    value: "fail",
    title: "fail · 模拟 500 失败 -> FAILED",
    description: "网关返回 HTTP 500，高优告警落为 FAILED，可演练一键重试。",
    activeClass: "border-[#E5B8B0] bg-[#FBF0EE] text-[#9B3B33] ring-1 ring-[#EED0CB]",
  },
  {
    value: "timeout",
    title: "timeout · 模拟超时 -> UNKNOWN",
    description: "网关模拟延迟超时，告警落为 UNKNOWN 并触发人工核对确认。",
    activeClass: "border-[#E2C68D] bg-[#FAF4E6] text-[#8B641E] ring-1 ring-[#EADAB7]",
  },
];

function isValidMode(value: unknown): value is SimulatorMode {
  return value === "ok" || value === "fail" || value === "timeout";
}

function modeBadge(mode: SimulatorMode | null, isUnavailable: boolean, isLoading: boolean) {
  if (isLoading && mode === null) {
    return {
      label: "状态检测中",
      className: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
    };
  }
  if (isUnavailable && mode === null) {
    return {
      label: "不可用 (503)",
      className: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    };
  }
  if (mode === "fail") {
    return {
      label: "故障模式 · fail",
      className: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    };
  }
  if (mode === "timeout") {
    return {
      label: "超时模式 · timeout",
      className: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    };
  }
  return {
    label: "正常模式 · ok",
    className: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
  };
}

/**
 * Demo-only admin toolbar for switching the internal Feishu simulator mode inline.
 * Mode explanations stay collapsible; non-ok states keep a persistent reset banner.
 */
export function DemoFaultDrillBar() {
  const { session, isLoading: isSessionLoading } = useAuthSession();
  const isDemoMode = !isSessionLoading && session?.auth_mode === "demo";

  const [activeMode, setActiveMode] = useState<SimulatorMode | null>(null);
  const [isLoadingMode, setIsLoadingMode] = useState(false);
  const [isUpdating, setIsUpdating] = useState(false);
  const [pendingMode, setPendingMode] = useState<SimulatorMode | null>(null);
  const [isExpanded, setIsExpanded] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const requestSeqRef = useRef(0);

  const fetchCurrentMode = useCallback(async () => {
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    setIsLoadingMode(true);

    try {
      const response = await fetch("/receiver/mode", { cache: "no-store" });
      if (requestSeqRef.current !== seq) {
        return;
      }
      if (!response.ok) {
        setActiveMode(null);
        setErrorMessage(
          response.status === 503
            ? "飞书仿真网关暂不可用（503），请确认仿真服务状态后重试。"
            : `获取仿真网关状态失败（HTTP ${response.status}）。`,
        );
        return;
      }
      const payload = (await response.json()) as SimulatorModeResponse;
      if (requestSeqRef.current !== seq) {
        return;
      }
      if (payload.status !== "available" || !isValidMode(payload.mode)) {
        setActiveMode(null);
        setErrorMessage("飞书仿真网关返回了无效的状态响应（503）。");
        return;
      }
      setActiveMode(payload.mode);
      setErrorMessage(null);
    } catch {
      // EXIT: Simulator unavailability stays isolated from admin workflows; operator can retry manually.
      if (requestSeqRef.current === seq) {
        setActiveMode(null);
        setErrorMessage("无法连接飞书仿真网关（503），请稍后重试。");
      }
    } finally {
      if (requestSeqRef.current === seq) {
        setIsLoadingMode(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!isDemoMode) {
      requestSeqRef.current += 1;
      setActiveMode(null);
      setErrorMessage(null);
      setIsLoadingMode(false);
      return;
    }
    void fetchCurrentMode();
  }, [isDemoMode, fetchCurrentMode]);

  const switchMode = useCallback(
    async (nextMode: SimulatorMode) => {
      if (isUpdating) {
        return;
      }
      const seq = requestSeqRef.current + 1;
      requestSeqRef.current = seq;
      setIsUpdating(true);
      setPendingMode(nextMode);
      setErrorMessage(null);

      try {
        const response = await fetch("/receiver/mode", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: nextMode }),
          cache: "no-store",
        });
        if (requestSeqRef.current !== seq) {
          return;
        }
        if (!response.ok) {
          setErrorMessage(
            response.status === 503
              ? "切换失败：飞书仿真网关暂不可用（503）。"
              : `切换仿真模式失败（HTTP ${response.status}）。`,
          );
          return;
        }
        const payload = (await response.json()) as SimulatorModeResponse;
        if (requestSeqRef.current !== seq) {
          return;
        }
        if (payload.status !== "available" || !isValidMode(payload.mode)) {
          setErrorMessage("切换失败：飞书仿真网关返回了无效响应（503）。");
          return;
        }
        setActiveMode(payload.mode);
      } catch {
        // EXIT: Mode switch failures preserve prior known state and surface an actionable error banner.
        if (requestSeqRef.current === seq) {
          setErrorMessage("切换失败：无法连接飞书仿真网关（503）。");
        }
      } finally {
        if (requestSeqRef.current === seq) {
          setIsUpdating(false);
          setPendingMode(null);
        }
      }
    },
    [isUpdating],
  );

  if (!isDemoMode) {
    return null;
  }

  const badge = modeBadge(activeMode, errorMessage !== null, isLoadingMode);
  const isFaultMode = activeMode === "fail" || activeMode === "timeout";

  return (
    <section
      aria-label="Demo 飞书仿真网关演练控制"
      className="mb-6 space-y-3"
    >
      {isFaultMode && (
        <div
          role="alert"
          className={`flex flex-col gap-3 rounded-xl border px-4 py-3.5 shadow-card sm:flex-row sm:items-center sm:justify-between ${
            activeMode === "fail"
              ? "border-[#E5B8B0] bg-[#FBF0EE] text-[#9B3B33]"
              : "border-[#E2C68D] bg-[#FAF4E6] text-[#8B641E]"
          }`}
        >
          <div className="flex items-start gap-3">
            <span
              className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border ${
                activeMode === "fail"
                  ? "border-[#E5B8B0] bg-white/80 text-[#9B3B33]"
                  : "border-[#E2C68D] bg-white/80 text-[#8B641E]"
              }`}
            >
              {activeMode === "fail" ? (
                <AlertTriangle className="h-4 w-4" />
              ) : (
                <Clock className="h-4 w-4" />
              )}
            </span>
            <div className="space-y-0.5 text-sm">
              <div className="font-semibold">
                {activeMode === "fail"
                  ? "故障演练已开启：飞书仿真网关当前处于 fail（模拟 500 失败 -> FAILED）"
                  : "故障演练已开启：飞书仿真网关当前处于 timeout（模拟超时 -> UNKNOWN）"}
              </div>
              <p className="text-xs opacity-90">
                {activeMode === "fail"
                  ? "高优工单紧急告警将模拟下游 500 报错并落为 FAILED，可用于验证一键重试闭环；演练结束后请恢复为 ok。"
                  : "高优工单紧急告警将模拟请求超时并落为 UNKNOWN（需人工核对后补发）；演练结束后请恢复为 ok。"}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void switchMode("ok")}
            disabled={isUpdating}
            className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-55 ${
              activeMode === "fail" ? "bg-[#9B3B33]" : "bg-[#8B641E]"
            }`}
          >
            {isUpdating && pendingMode === "ok" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RotateCcw className="h-3.5 w-3.5" />
            )}
            <span>恢复正常 (ok)</span>
          </button>
        </div>
      )}

      <div className="rounded-xl border border-hairline bg-stonewash/70 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="flex h-6 w-6 items-center justify-center rounded-md border border-hairline bg-white text-celadon">
              <SlidersHorizontal className="h-3.5 w-3.5" />
            </span>
            <span className="text-xs font-medium text-ink-primary">
              演练控制：飞书仿真网关
            </span>
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.className}`}
            >
              {activeMode === "ok" && <CheckCircle2 className="h-3 w-3" />}
              {badge.label}
            </span>

            <div
              role="group"
              aria-label="飞书仿真网关模式切换"
              className="inline-flex items-center gap-0.5 rounded-lg border border-hairline bg-white p-0.5"
            >
              {MODE_OPTIONS.map((option) => {
                const isSelected = activeMode === option.value;
                const isPending = isUpdating && pendingMode === option.value;
                return (
                  <button
                    key={option.value}
                    type="button"
                    disabled={isUpdating}
                    onClick={() => void switchMode(option.value)}
                    aria-pressed={isSelected}
                    title={option.title}
                    className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] font-semibold transition-colors disabled:opacity-55 ${
                      isSelected
                        ? option.activeClass
                        : "border-transparent bg-transparent text-ink-secondary hover:bg-porcelain hover:text-ink-primary"
                    }`}
                  >
                    <span>{option.value}</span>
                    {isPending && (
                      <Loader2 className="h-3 w-3 shrink-0 animate-spin" />
                    )}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={() => setIsExpanded((prev) => !prev)}
              aria-expanded={isExpanded}
              aria-controls="demo-fault-drill-panel"
              className="inline-flex items-center gap-0.5 rounded-md px-1 py-0.5 text-[11px] text-ink-muted transition-colors hover:text-ink-primary"
            >
              <span>{isExpanded ? "收起说明" : "说明"}</span>
              {isExpanded ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>
          </div>

          <button
            type="button"
            onClick={() => void fetchCurrentMode()}
            disabled={isLoadingMode || isUpdating}
            className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-white px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:bg-porcelain hover:text-ink-primary disabled:opacity-55"
          >
            <RefreshCw
              className={`h-3 w-3 ${isLoadingMode ? "animate-spin" : ""}`}
            />
            <span>刷新状态</span>
          </button>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="mx-4 mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#EED0CB] bg-[#FBF0EE] px-3 py-2 text-xs text-[#9B3B33]"
          >
            <span className="inline-flex items-center gap-1.5">
              <WifiOff className="h-3.5 w-3.5 shrink-0" />
              <span>{errorMessage}</span>
            </span>
            <button
              type="button"
              onClick={() => void fetchCurrentMode()}
              disabled={isLoadingMode || isUpdating}
              className="rounded-md border border-[#E5B8B0] bg-white px-2 py-0.5 text-[11px] font-medium text-[#9B3B33] hover:bg-[#FBF0EE] disabled:opacity-55"
            >
              重试连接
            </button>
          </div>
        )}

        {isExpanded && (
          <div
            id="demo-fault-drill-panel"
            className="rounded-b-xl border-t border-hairline bg-white/85 px-4 py-3.5"
          >
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              {MODE_OPTIONS.map((option) => (
                <div
                  key={option.value}
                  className="rounded-lg border border-hairline bg-porcelain/70 p-3"
                >
                  <div className="flex items-center justify-between gap-2 text-xs font-semibold text-ink-primary">
                    <span>{option.title}</span>
                    {activeMode === option.value && (
                      <span className="shrink-0 rounded-full border border-hairline bg-white px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
                        当前
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-ink-secondary">
                    {option.description}
                  </p>
                </div>
              ))}
            </div>
            <p className="mt-2.5 text-[11px] text-ink-muted">
              仅用于当前 Demo 环境中的飞书仿真网关演练（切换仅影响当前仿真进程，企业模式自动隐藏且不影响独立验收环境）。
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
