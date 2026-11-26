import { Coins, Flame, Inbox, Layers } from "lucide-react";
import { formatNumber, formatUsd } from "@/lib/format";
import type { AdminTicketKpi } from "@/lib/types";

export function AdminKpiStrip({ kpi }: { kpi: AdminTicketKpi | null }) {
  const hasUnknownUsage = (kpi?.unknown_usage_runs ?? 0) > 0;
  const hasUnknownCost = (kpi?.unknown_cost_runs ?? 0) > 0;

  return (
    <section aria-label="全局运营指标" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <div className="editorial-card p-5">
        <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
          <span>工单总数</span>
          <Layers className="h-4 w-4 text-ink-muted" strokeWidth={1.7} />
        </div>
        <div className="mt-3 text-2xl font-semibold text-ink-primary tabular-nums">
          {kpi ? formatNumber(kpi.total) : "—"}
        </div>
        <p className="mt-1 text-xs text-ink-muted">SQLite 全库累计工单</p>
      </div>

      <div className="editorial-card p-5">
        <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
          <span>待处理工单</span>
          <Inbox className="h-4 w-4 text-[#8B641E]" strokeWidth={1.7} />
        </div>
        <div className="mt-3 text-2xl font-semibold text-ink-primary tabular-nums">
          {kpi ? formatNumber(kpi.pending) : "—"}
        </div>
        <p className="mt-1 text-xs text-ink-muted">当前状态为「待处理」</p>
      </div>

      <div className="editorial-card p-5">
        <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
          <span>高优先级工单</span>
          <Flame className="h-4 w-4 text-[#9B3B33]" strokeWidth={1.7} />
        </div>
        <div className="mt-3 text-2xl font-semibold text-[#9B3B33] tabular-nums">
          {kpi ? formatNumber(kpi.high_priority) : "—"}
        </div>
        <p className="mt-1 text-xs text-ink-muted">当前生效高优告警范围</p>
      </div>

      <div className="editorial-card p-5">
        <div className="flex items-center justify-between text-xs font-medium text-ink-secondary">
          <span>累计 Token 与成本</span>
          <Coins className="h-4 w-4 text-celadon" strokeWidth={1.7} />
        </div>
        <div className="mt-3 flex items-baseline gap-2">
          <span className="text-2xl font-semibold text-ink-primary tabular-nums">
            {kpi ? formatNumber(kpi.total_tokens) : "—"}
          </span>
          <span className="text-xs font-medium text-ink-secondary tabular-nums">
            {kpi ? formatUsd(kpi.estimated_cost) : ""}
          </span>
        </div>
        {hasUnknownUsage || hasUnknownCost ? (
          <p className="mt-1 text-xs text-[#8B641E] tabular-nums">
            部分统计：含{" "}
            {hasUnknownUsage ? `${kpi?.unknown_usage_runs} 次用量未知` : ""}
            {hasUnknownUsage && hasUnknownCost ? " / " : ""}
            {hasUnknownCost ? `${kpi?.unknown_cost_runs} 次成本未计` : ""}
          </p>
        ) : (
          <p className="mt-1 text-xs text-ink-muted">已统计全部运行开销（USD）</p>
        )}
      </div>
    </section>
  );
}
