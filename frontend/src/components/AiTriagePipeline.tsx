import {
  AlertCircle,
  AlertTriangle,
  Check,
  Clock,
  Loader2,
  Minus,
  Sparkles,
} from "lucide-react";
import { formatLatency } from "@/lib/format";
import {
  buildLiveTriagePipeline,
  type LiveTriageState,
} from "@/lib/liveTriagePipeline";
import {
  buildTriagePipeline,
  type LiveToolCallSummary,
  type PipelineStage,
  type PipelineStageStatus,
} from "@/lib/triagePipeline";
import type { AdminTicketDetail } from "@/lib/types";

export interface AiTriagePipelineProps {
  detail: AdminTicketDetail;
  variant?: "full" | "compact";
  isRunning?: boolean;
  receiverCount?: number | null;
  liveState?: LiveTriageState | null;
}

interface StageStyleSpec {
  indicator: string;
  pill: string;
  rowBorder: string;
}

const STATUS_STYLES: Record<PipelineStageStatus, StageStyleSpec> = {
  completed: {
    indicator: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
    pill: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
    rowBorder: "border-hairline",
  },
  warning: {
    indicator: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    pill: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    rowBorder: "border-[#EADAB7]",
  },
  failed: {
    indicator: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    pill: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    rowBorder: "border-[#EED0CB]",
  },
  skipped: {
    indicator: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
    pill: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
    rowBorder: "border-hairline/80",
  },
  running: {
    indicator: "border-[#D4DFEC] bg-[#EEF2F7] text-[#4A6282]",
    pill: "border-[#D4DFEC] bg-[#EEF2F7] text-[#4A6282]",
    rowBorder: "border-[#D4DFEC]",
  },
};

function StageStatusIcon({
  status,
  compact = false,
}: {
  status: PipelineStageStatus;
  compact?: boolean;
}) {
  const iconClass = compact ? "h-3.5 w-3.5" : "h-4 w-4";
  switch (status) {
    case "completed":
      return <Check className={iconClass} aria-hidden="true" />;
    case "warning":
      return <AlertTriangle className={iconClass} aria-hidden="true" />;
    case "failed":
      return <AlertCircle className={iconClass} aria-hidden="true" />;
    case "running":
      return (
        <Loader2 className={`${iconClass} animate-spin`} aria-hidden="true" />
      );
    case "skipped":
      return <Minus className={iconClass} aria-hidden="true" />;
  }
}

const LIVE_TOOL_STATUS_META: Record<
  LiveToolCallSummary["status"],
  { label: string; style: string }
> = {
  ok: {
    label: "正常",
    style: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
  },
  not_found: {
    label: "未找到",
    style: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
  },
  denied: {
    label: "受限",
    style: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
  },
};

function FullStageRow({
  stage,
  isLast,
}: {
  stage: PipelineStage;
  isLast: boolean;
}) {
  const style = STATUS_STYLES[stage.status];
  const isRunningStage = stage.status === "running";
  return (
    <li className="relative flex gap-3.5 pb-5 last:pb-0">
      {!isLast && (
        <span
          aria-hidden="true"
          className="absolute left-[15px] top-9 bottom-0 w-px bg-hairline"
        />
      )}

      <div className="relative z-10 flex shrink-0 flex-col items-center">
        <span
          className={`inline-flex h-8 w-8 items-center justify-center rounded-full border shadow-card ${style.indicator} ${isRunningStage ? "ring-2 ring-[#D4DFEC]/80" : ""}`}
          title={`步骤 ${stage.stepNo}：${stage.statusLabel}`}
        >
          <StageStatusIcon status={stage.status} />
        </span>
      </div>

      <div
        className={`min-w-0 flex-1 rounded-xl border bg-porcelain/65 px-4 py-3 transition-colors ${style.rowBorder}`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-semibold text-ink-muted tabular-nums">
              0{stage.stepNo}
            </span>
            <h3 className="text-sm font-semibold text-ink-primary">
              {stage.title}
            </h3>
            <span
              className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${style.pill}`}
            >
              {isRunningStage && (
                <span
                  aria-hidden="true"
                  className="mr-1.5 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-[#4A6282]"
                />
              )}
              {stage.statusLabel}
            </span>
          </div>

          {stage.latencyMs !== null && (
            <span className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2 py-0.5 font-mono text-[11px] text-ink-secondary tabular-nums">
              <Clock className="h-3 w-3 text-ink-muted" aria-hidden="true" />
              {formatLatency(stage.latencyMs)}
            </span>
          )}
        </div>

        <p className="mt-1.5 text-sm leading-relaxed text-ink-secondary">
          {stage.summary}
        </p>

        {stage.facts.length > 0 && (
          <ul className="mt-2.5 flex flex-wrap gap-1.5" aria-label={`${stage.title}核查事实`}>
            {stage.facts.map((fact, index) => (
              <li
                key={`${stage.key}-fact-${index}`}
                className="rounded-md border border-hairline bg-white px-2.5 py-1 text-xs text-ink-primary"
              >
                {fact}
              </li>
            ))}
          </ul>
        )}

        {stage.liveToolCalls && stage.liveToolCalls.length > 0 && (
          <ul
            className="mt-2.5 space-y-1.5"
            aria-label="实时只读工具调用记录"
          >
            {stage.liveToolCalls.map((call) => {
              const callMeta = LIVE_TOOL_STATUS_META[call.status];
              return (
                <li
                  key={`live-tool-${call.seqNo}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-white px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                      #{call.seqNo}
                    </span>
                    <span className="font-mono font-medium text-ink-primary">
                      {call.toolName}
                      {call.orderId ? `(${call.orderId})` : ""}
                    </span>
                    <span
                      className={`inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${callMeta.style}`}
                    >
                      {callMeta.label}
                    </span>
                    <span className="text-ink-secondary">{call.summary}</span>
                  </div>
                  <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                    {formatLatency(call.latencyMs)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </li>
  );
}

function CompactStageRow({ stage }: { stage: PipelineStage }) {
  const style = STATUS_STYLES[stage.status];
  return (
    <li className={`rounded-lg border bg-porcelain/60 px-3 py-2.5 ${style.rowBorder}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border ${style.indicator}`}
          >
            <StageStatusIcon status={stage.status} compact />
          </span>
          <span className="font-mono text-[11px] font-semibold text-ink-muted tabular-nums">
            {stage.stepNo}
          </span>
          <span className="text-xs font-semibold text-ink-primary">
            {stage.title}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {stage.latencyMs !== null && (
            <span className="font-mono text-[11px] text-ink-muted tabular-nums">
              {formatLatency(stage.latencyMs)}
            </span>
          )}
          <span
            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${style.pill}`}
          >
            {stage.statusLabel}
          </span>
        </div>
      </div>

      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
        {stage.summary}
      </p>

      {stage.facts.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {stage.facts.map((fact, index) => (
            <span
              key={`${stage.key}-compact-fact-${index}`}
              className="rounded border border-hairline bg-white px-1.5 py-0.5 text-[11px] text-ink-primary"
            >
              {fact}
            </span>
          ))}
        </div>
      )}
    </li>
  );
}

/**
 * Reusable 5-step causal AI triage pipeline visualization in full or compact layout.
 */
export function AiTriagePipeline({
  detail,
  variant = "full",
  isRunning = false,
  receiverCount = null,
  liveState = null,
}: AiTriagePipelineProps) {
  const model = liveState
    ? buildLiveTriagePipeline(liveState, { receiverCount })
    : buildTriagePipeline(detail, { isRunning, receiverCount });
  const effectiveIsRunning = liveState ? liveState.isRunning : isRunning;
  const runBadgeText = model.effectiveRun
    ? `生效运行 Run #${model.effectiveRun.run_no}`
    : "无生效运行";
  const runBadgeStyle = model.effectiveRun
    ? "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]"
    : "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]";

  if (variant === "compact") {
    return (
      <section
        aria-label="AI 研判与决策流水线"
        className="editorial-card space-y-3 p-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
          <div className="flex items-center gap-1.5">
            <Sparkles className="h-4 w-4 text-celadon" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-ink-primary">
              AI 研判与决策流水线
            </h3>
          </div>
          <span
            className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums ${runBadgeStyle}`}
          >
            {runBadgeText}
          </span>
        </div>

        {model.isRetainedFallback && model.effectiveRun && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-lg border border-[#EADAB7] bg-[#FAF4E6] px-3 py-2 text-xs text-[#8B641E]"
          >
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              最新分析{model.latestRun ? ` Run #${model.latestRun.run_no}` : ""}失败，以下工具与定级事实沿用{" "}
              <strong>Run #{model.effectiveRun.run_no}</strong>。
            </span>
          </div>
        )}

        <ol className="space-y-2">
          {model.stages.map((stage) => (
            <CompactStageRow key={stage.key} stage={stage} />
          ))}
        </ol>
      </section>
    );
  }

  return (
    <section
      aria-label="AI 研判与决策流水线"
      className="editorial-card p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline pb-4">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-celadon" aria-hidden="true" />
          <h2 className="text-base font-semibold text-ink-primary">
            AI 研判与决策流水线
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {effectiveIsRunning && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#D4DFEC] bg-[#EEF2F7] px-2.5 py-0.5 text-xs font-medium text-[#4A6282]">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
              <span>
                {liveState?.runNo ? `实时分析中 · Run #${liveState.runNo}` : "实时分析中"}
              </span>
            </span>
          )}
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-xs font-medium tabular-nums ${runBadgeStyle}`}
          >
            {runBadgeText}
          </span>
        </div>
      </div>

      {model.isRetainedFallback && model.effectiveRun && (
        <div
          role="status"
          className="mt-4 flex items-start gap-2.5 rounded-xl border border-[#EADAB7] bg-[#FAF4E6] px-4 py-3 text-xs leading-relaxed text-[#8B641E]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-semibold">
              最近一次重新分析失败，系统已保留历史生效快照（Run #{model.effectiveRun.run_no}）
            </p>
            <p className="mt-0.5">
              下方第 2～4 步展示的订单、付款及定级事实均归属{" "}
              <span className="font-mono font-medium">
                Run #{model.effectiveRun.run_no}
              </span>
              {detail.analysis_error ? `；最新失败原因：${detail.analysis_error}` : "。"}
            </p>
          </div>
        </div>
      )}

      <ol className="mt-5">
        {model.stages.map((stage, index) => (
          <FullStageRow
            key={stage.key}
            stage={stage}
            isLast={index === model.stages.length - 1}
          />
        ))}
      </ol>
    </section>
  );
}
