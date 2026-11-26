"use client";

import { useState } from "react";
import {
  BellRing,
  ChevronDown,
  ChevronRight,
  Cpu,
  History,
  Wrench,
} from "lucide-react";
import {
  formatDateTime,
  formatEventType,
  formatLatency,
  formatNumber,
  formatUsd,
} from "@/lib/format";
import type {
  AnalysisRun,
  NotificationAttempt,
  TicketEvent,
} from "@/lib/types";
import { AnalysisBadge, NotificationBadge, PriorityBadge } from "./Badges";

function JsonBlock({ label, value }: { label: string; value: unknown }) {
  return (
    <div>
      <div className="mb-1 text-[11px] font-medium uppercase tracking-wider text-ink-muted">
        {label}
      </div>
      <pre className="max-h-56 overflow-x-auto rounded-lg border border-hairline bg-porcelain p-2.5 font-mono text-[11px] leading-relaxed text-ink-primary">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

export function TicketAuditTimeline({
  runs,
  attempts,
  events,
}: {
  runs: AnalysisRun[];
  attempts: NotificationAttempt[];
  events: TicketEvent[];
}) {
  const defaultExpandedId = runs.length > 0 ? runs[0].id : null;
  const [expandedRunIds, setExpandedRunIds] = useState<Record<number, boolean>>(
    defaultExpandedId ? { [defaultExpandedId]: true } : {},
  );

  function toggleRun(runId: number) {
    setExpandedRunIds((prev) => ({
      ...prev,
      [runId]: !prev[runId],
    }));
  }

  return (
    <div className="space-y-6">
      <section aria-label="AI 分析与工具调用记录" className="editorial-card p-6">
        <div className="flex items-center justify-between border-b border-hairline pb-4">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-celadon" />
            <h2 className="text-base font-semibold text-ink-primary">
              分析执行记录与工具调用链
            </h2>
          </div>
          <span className="text-xs text-ink-muted tabular-nums">
            共 {runs.length} 次运行
          </span>
        </div>

        {runs.length === 0 ? (
          <p className="mt-4 text-sm text-ink-secondary">暂无分析执行记录。</p>
        ) : (
          <div className="mt-4 space-y-3">
            {runs.map((run) => {
              const isOpen = Boolean(expandedRunIds[run.id]);
              return (
                <div
                  key={run.id}
                  className="overflow-hidden rounded-xl border border-hairline bg-porcelain/50"
                >
                  <button
                    type="button"
                    onClick={() => toggleRun(run.id)}
                    aria-expanded={isOpen}
                    className="flex w-full flex-wrap items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-stonewash/60"
                  >
                    <div className="flex flex-wrap items-center gap-2.5">
                      {isOpen ? (
                        <ChevronDown className="h-4 w-4 text-ink-secondary" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-ink-secondary" />
                      )}
                      <span className="font-mono text-xs font-semibold text-ink-primary tabular-nums">
                        Run #{run.run_no}
                      </span>
                      <span className="rounded border border-hairline bg-white px-2 py-0.5 text-[11px] text-ink-secondary">
                        {run.trigger_type}
                      </span>
                      <AnalysisBadge status={run.status} />
                      {run.priority && <PriorityBadge priority={run.priority} />}
                      {run.model_name && (
                        <span className="font-mono text-xs text-ink-secondary">
                          {run.model_name}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-4 font-mono text-xs text-ink-secondary tabular-nums">
                      <span>耗时 {formatLatency(run.latency_ms)}</span>
                      <span>
                        Token{" "}
                        {run.total_tokens !== null
                          ? formatNumber(run.total_tokens)
                          : "未知"}
                      </span>
                      <span>
                        成本{" "}
                        {run.estimated_cost_usd !== null
                          ? formatUsd(run.estimated_cost_usd)
                          : "未知"}
                      </span>
                      <span>{formatDateTime(run.created_at)}</span>
                    </div>
                  </button>

                  {isOpen && (
                    <div className="space-y-4 border-t border-hairline bg-white p-4">
                      {run.error_message && (
                        <div className="rounded-lg border border-[#EED0CB] bg-[#FBF0EE] px-3.5 py-2.5 text-xs text-[#9B3B33]">
                          <strong>失败原因：</strong>
                          {run.error_message}
                        </div>
                      )}

                      <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                        <div className="rounded-lg border border-hairline/70 bg-porcelain px-3 py-2">
                          <span className="text-ink-muted">分类结果</span>
                          <div className="mt-0.5 font-medium text-ink-primary">
                            {run.category ?? "—"}
                          </div>
                        </div>
                        <div className="rounded-lg border border-hairline/70 bg-porcelain px-3 py-2">
                          <span className="text-ink-muted">Prompt Tokens</span>
                          <div className="mt-0.5 font-mono text-ink-primary tabular-nums">
                            {formatNumber(run.prompt_tokens)}
                          </div>
                        </div>
                        <div className="rounded-lg border border-hairline/70 bg-porcelain px-3 py-2">
                          <span className="text-ink-muted">Completion Tokens</span>
                          <div className="mt-0.5 font-mono text-ink-primary tabular-nums">
                            {formatNumber(run.completion_tokens)}
                          </div>
                        </div>
                        <div className="rounded-lg border border-hairline/70 bg-porcelain px-3 py-2">
                          <span className="text-ink-muted">工具调用数</span>
                          <div className="mt-0.5 font-mono text-ink-primary tabular-nums">
                            {run.tool_calls.length}
                          </div>
                        </div>
                      </div>

                      {run.summary && (
                        <div className="text-xs leading-relaxed text-ink-secondary">
                          <span className="font-medium text-ink-primary">
                            本次摘要：
                          </span>
                          {run.summary}
                        </div>
                      )}

                      {run.suggestion && (
                        <div className="text-xs leading-relaxed text-ink-secondary">
                          <span className="font-medium text-ink-primary">
                            本次建议：
                          </span>
                          {run.suggestion}
                        </div>
                      )}

                      <div>
                        <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-ink-primary">
                          <Wrench className="h-3.5 w-3.5 text-celadon" />
                          <span>工具调用明细（{run.tool_calls.length}）</span>
                        </div>
                        {run.tool_calls.length === 0 ? (
                          <p className="text-xs text-ink-muted">
                            本次运行未发起工具调用。
                          </p>
                        ) : (
                          <div className="space-y-3">
                            {run.tool_calls.map((tc) => (
                              <div
                                key={tc.id}
                                className="rounded-lg border border-hairline bg-stonewash/35 p-3"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline/70 pb-2 text-xs">
                                  <div className="flex items-center gap-2">
                                    <span className="font-mono text-ink-muted tabular-nums">
                                      #{tc.seq_no}
                                    </span>
                                    <span className="font-mono font-semibold text-celadon">
                                      {tc.tool_name}
                                    </span>
                                  </div>
                                  <span className="font-mono text-ink-muted tabular-nums">
                                    {formatLatency(tc.latency_ms)} ·{" "}
                                    {formatDateTime(tc.created_at)}
                                  </span>
                                </div>
                                <div className="mt-2.5 grid grid-cols-1 gap-3 lg:grid-cols-2">
                                  <JsonBlock label="Arguments" value={tc.arguments} />
                                  <JsonBlock label="Result" value={tc.result} />
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section aria-label="通知投递历史" className="editorial-card p-6">
        <div className="flex items-center justify-between border-b border-hairline pb-4">
          <div className="flex items-center gap-2">
            <BellRing className="h-4 w-4 text-celadon" />
            <h2 className="text-base font-semibold text-ink-primary">
              紧急通知投递流水
            </h2>
          </div>
          <span className="text-xs text-ink-muted tabular-nums">
            共 {attempts.length} 条记录
          </span>
        </div>

        {attempts.length === 0 ? (
          <p className="mt-4 text-sm text-ink-secondary">
            暂无紧急通知投递记录（仅高优先级工单触发飞书告警）。
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {attempts.map((attempt) => (
              <div
                key={attempt.id}
                className="rounded-xl border border-hairline bg-porcelain/60 p-4 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-semibold text-ink-primary tabular-nums">
                      Attempt #{attempt.id}
                    </span>
                    <NotificationBadge status={attempt.status} />
                    <span className="rounded border border-hairline bg-white px-2 py-0.5 text-ink-secondary">
                      {attempt.trigger_type}
                    </span>
                    {attempt.http_status !== null && (
                      <span className="font-mono text-ink-secondary tabular-nums">
                        HTTP {attempt.http_status}
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-ink-muted tabular-nums">
                    {formatLatency(attempt.latency_ms)} ·{" "}
                    {formatDateTime(attempt.created_at)}
                  </div>
                </div>

                {attempt.destination_id && (
                  <p className="mt-2 font-mono text-[11px] text-ink-muted">
                    目标通道：{attempt.destination_id}
                  </p>
                )}

                <pre className="mt-2.5 whitespace-pre-wrap rounded-lg border border-hairline bg-white p-3 font-sans text-xs leading-relaxed text-ink-primary">
                  {attempt.payload_text}
                </pre>

                {attempt.error_message && (
                  <p className="mt-2 text-[#9B3B33]">
                    错误信息：{attempt.error_message}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section aria-label="审计事件时间线" className="editorial-card p-6">
        <div className="flex items-center justify-between border-b border-hairline pb-4">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-celadon" />
            <h2 className="text-base font-semibold text-ink-primary">
              审计事件时间线
            </h2>
          </div>
          <span className="text-xs text-ink-muted tabular-nums">
            共 {events.length} 条事件
          </span>
        </div>

        {events.length === 0 ? (
          <p className="mt-4 text-sm text-ink-secondary">暂无审计事件。</p>
        ) : (
          <ol className="mt-4 space-y-3">
            {events.map((evt) => (
              <li
                key={evt.id}
                className="rounded-xl border border-hairline bg-porcelain/50 p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-ink-primary">
                      {formatEventType(evt.event_type)}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      {evt.event_type}
                    </span>
                    <span className="rounded bg-stonewash px-2 py-0.5 text-[11px] text-ink-secondary">
                      actor: {evt.actor}
                    </span>
                  </div>
                  <span className="font-mono text-ink-muted tabular-nums">
                    {formatDateTime(evt.created_at)}
                  </span>
                </div>
                {Object.keys(evt.payload ?? {}).length > 0 && (
                  <pre className="mt-2 overflow-x-auto rounded-lg border border-hairline bg-white p-2.5 font-mono text-[11px] text-ink-secondary">
                    {JSON.stringify(evt.payload, null, 2)}
                  </pre>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
