import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { formatShortDateTime, truncateSummary } from "@/lib/format";
import type { AdminTicketListItem, AuthMode } from "@/lib/types";
import {
  AnalysisBadge,
  NotificationBadge,
  PriorityBadge,
  StatusBadge,
} from "./Badges";

export function AdminTicketTable({
  items,
  isLoading,
  isEmptyDatabase = false,
  mode = null,
}: {
  items: AdminTicketListItem[];
  isLoading: boolean;
  isEmptyDatabase?: boolean;
  mode?: AuthMode | null;
}) {
  if (!isLoading && items.length === 0) {
    if (isEmptyDatabase) {
      return (
        <div className="editorial-card px-6 py-12 text-center">
          <h2 className="text-base font-semibold text-ink-primary">
            系统已就绪，当前暂无工单
          </h2>
          <p className="mx-auto mt-2 max-w-xl text-xs leading-relaxed text-ink-secondary">
            沙箱订单（A1001 / A1002）与处理部门已自动预置，可前往客户门户提交首张工单以体验完整 AI 查证与分流流程。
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
