import Link from "next/link";
import { ArrowUpRight, Loader2, Sparkles } from "lucide-react";
import {
  demoSampleAcceptedLabel,
  type DemoSampleStep,
} from "@/lib/demoSampleRunner";
import { formatShortDateTime, truncateSummary } from "@/lib/format";
import type { AdminTicketListItem, AuthMode } from "@/lib/types";
import {
  AnalysisBadge,
  NotificationBadge,
  PriorityBadge,
  StatusBadge,
} from "./Badges";

export interface DemoSampleIntakeControls {
  steps: readonly DemoSampleStep[];
  isRunning: boolean;
  onRun: () => void;
}

export function AdminTicketTable({
  items,
  isLoading,
  isEmptyDatabase = false,
  mode = null,
  demoSampleIntake = null,
}: {
  items: AdminTicketListItem[];
  isLoading: boolean;
  isEmptyDatabase?: boolean;
  mode?: AuthMode | null;
  demoSampleIntake?: DemoSampleIntakeControls | null;
}) {
  if (!isLoading && items.length === 0) {
    if (isEmptyDatabase) {
      return (
        <div className="editorial-card px-6 py-12 text-center">
          <h2 className="text-base font-semibold text-ink-primary">
            系统已就绪，当前暂无工单
          </h2>
          <p className="mx-auto mt-2 max-w-xl text-xs leading-relaxed text-ink-secondary">
            12 笔沙箱订单与支付数据及处理部门已自动预置，可前往客户门户提交首张工单以体验完整 AI 查证与分流流程。
          </p>
          <div className="mt-5 flex flex-wrap items-center justify-center gap-3">
            <Link href="/" className="btn-primary">
              前往客户门户提交工单
            </Link>
            {mode === "demo" && (
              <Link href="/admin/compare" className="btn-secondary">
                进入双单对照演练（A1002 vs A1001）
              </Link>
            )}
          </div>

          {mode === "demo" && demoSampleIntake && (
            <div className="mt-6 rounded-xl border border-dashed border-celadon-ring bg-celadon-wash/30 px-4 py-4 text-left">
              <p className="flex items-center gap-1.5 text-sm font-medium text-ink-primary">
                <Sparkles className="h-4 w-4 text-celadon" aria-hidden="true" />
                <span>一键生成 2 张真实模型示例工单</span>
              </p>
              <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                仅在你点击后，按顺序向真实受理接口提交订单 A1002（疑似重复扣款）与 A1001（单笔扣款），会实际调用模型并生成真实工单；符合高优条件的案例将触发仿真飞书告警，研判与通知结果可在下方列表及详情页查看。
              </p>
              <button
                type="button"
                onClick={demoSampleIntake.onRun}
                disabled={demoSampleIntake.isRunning}
                aria-busy={demoSampleIntake.isRunning}
                className="btn-primary mt-3"
              >
                {demoSampleIntake.isRunning ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>运行 2 条真实模型示例（A1002 + A1001）</span>
              </button>
              <ul
                aria-live="polite"
                className="mt-3 space-y-1 text-xs leading-relaxed"
              >
                {demoSampleIntake.steps.map((step) => (
                  <li key={step.key} className="flex flex-wrap items-baseline gap-2">
                    <span className="font-mono font-semibold text-ink-primary tabular-nums">
                      {step.key}
                    </span>
                    <span className={DEMO_STEP_STATUS_META[step.status].className}>
                      {DEMO_STEP_STATUS_META[step.status].text(step)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      );
    }

    return (
      <div className="editorial-card px-6 py-14 text-center">
        <p className="text-sm font-medium text-ink-primary">暂无符合条件的工单</p>
        <p className="mt-1 text-xs text-ink-muted">
          尝试调整筛选条件或清空关键词后重新检索。
        </p>
      </div>
    );
  }

  return (
    <div className="editorial-card overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[980px] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-hairline bg-porcelain text-xs font-medium text-ink-secondary">
              <th className="px-4 py-3.5">工单编号</th>
              <th className="px-4 py-3.5">客户</th>
              <th className="px-4 py-3.5">问题摘要</th>
              <th className="px-4 py-3.5">AI 分类 / 优先级</th>
              <th className="px-4 py-3.5">部门 / 负责人</th>
              <th className="px-4 py-3.5">处理状态</th>
              <th className="px-4 py-3.5">通知状态</th>
              <th className="px-4 py-3.5">创建时间</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/70">
            {items.map((item) => {
              const useFallbackSummary =
                !item.ai_summary || item.analysis_status === "FAILED";
              const summaryText = useFallbackSummary
                ? truncateSummary(item.description, 50)
                : item.ai_summary!;

              return (
                <tr
                  key={item.ticket_no}
                  className="transition-colors hover:bg-porcelain/75"
                >
                  <td className="px-4 py-3.5 align-top">
                    <Link
                      href={`/admin/tickets/${encodeURIComponent(item.ticket_no)}`}
                      className="group inline-flex items-center gap-1 font-mono text-xs font-semibold text-celadon hover:text-celadon-hover tabular-nums"
                    >
                      <span>{item.ticket_no}</span>
                      <ArrowUpRight className="h-3.5 w-3.5 opacity-60 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                    </Link>
                    <div className="mt-1.5">
                      <AnalysisBadge status={item.analysis_status} />
                    </div>
                  </td>

                  <td className="px-4 py-3.5 align-top">
                    <div className="font-medium text-ink-primary">
                      {item.customer_name}
                    </div>
                    <div className="mt-0.5 text-xs text-ink-muted">
                      {item.customer_email}
                    </div>
                  </td>

                  <td className="max-w-xs px-4 py-3.5 align-top">
                    <p className="line-clamp-2 text-xs leading-relaxed text-ink-primary">
                      {summaryText}
                    </p>
                    {useFallbackSummary && (
                      <span className="mt-1.5 inline-block rounded border border-hairline bg-stonewash px-1.5 py-0.5 text-[10px] text-ink-secondary">
                        {item.analysis_status === "FAILED"
                          ? "分析失败 · 原文前50字"
                          : "原文摘录"}
                      </span>
                    )}
                  </td>

                  <td className="px-4 py-3.5 align-top">
                    <div className="text-xs font-medium text-ink-primary">
                      {item.ai_category ?? "未分类"}
                    </div>
                    <div className="mt-1.5">
                      <PriorityBadge priority={item.ai_priority} />
                    </div>
                  </td>

                  <td className="px-4 py-3.5 align-top">
                    <div className="text-xs font-medium text-ink-primary">
                      {item.department_name ?? "未分配部门"}
                    </div>
                    <div className="mt-0.5 text-xs text-ink-secondary">
                      {item.assignee_name ?? "未指定"}
                    </div>
                  </td>

                  <td className="px-4 py-3.5 align-top">
                    <StatusBadge status={item.status} />
                  </td>

                  <td className="px-4 py-3.5 align-top">
                    <NotificationBadge status={item.notification_status} />
                  </td>

                  <td className="whitespace-nowrap px-4 py-3.5 align-top font-mono text-xs text-ink-secondary tabular-nums">
                    {formatShortDateTime(item.created_at)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const DEMO_STEP_STATUS_META: Record<
  DemoSampleStep["status"],
  { className: string; text: (step: DemoSampleStep) => string }
> = {
  pending: { className: "text-ink-muted", text: () => "等待" },
  running: { className: "text-celadon", text: () => "提交中" },
  succeeded: {
    className: "text-[#3B6757]",
    text: (step) => demoSampleAcceptedLabel(step.ticketNo),
  },
  failed: {
    className: "text-[#9B3B33]",
    text: (step) => (step.error ? `失败：${step.error}` : "失败（未返回错误详情）"),
  },
};
