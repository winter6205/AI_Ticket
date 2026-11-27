"use client";

import Link from "next/link";
import { usePublicConfig } from "@/lib/usePublicConfig";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  Flame,
  GitCompareArrows,
  Layers,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import { AdminKpiStrip } from "@/components/AdminKpiStrip";
import { AdminTicketTable } from "@/components/AdminTicketTable";
import { adminErrorMessage, isUnauthorized } from "@/lib/adminErrors";
import { type AdminQueueTab, filterItemsByQueue } from "@/lib/adminQueue";
import { fetchAdminTickets, fetchDepartments } from "@/lib/api";
import {
  createDemoSampleSteps,
  isDemoSampleRunActive,
  runDemoSampleIntake,
  type DemoSampleRunResult,
  type DemoSampleStep,
} from "@/lib/demoSampleRunner";
import type {
  AdminTicketFilters,
  AdminTicketKpi,
  AdminTicketListItem,
  Department,
} from "@/lib/types";

const QUEUE_TABS: Array<{
  id: AdminQueueTab;
  label: string;
  description: string;
  icon: typeof Layers;
}> = [
  {
    id: "all",
    label: "全部工单",
    description: "查看当前筛选条件下的全部工单",
    icon: Layers,
  },
  {
    id: "urgent",
    label: "高优急件",
    description: "聚焦 AI 判定为高优先级的紧急工单",
    icon: Flame,
  },
  {
    id: "attention",
    label: "需人工介入",
    description: "包含分析失败或告警投递异常的工单",
    icon: AlertTriangle,
  },
];

export default function AdminDashboardPage() {
  const mode = usePublicConfig();
  const [recent, setRecent] = useState("");
  useEffect(() => setRecent(sessionStorage.getItem("recentTicketNo") || ""), []);
  const router = useRouter();
  const pathname = usePathname();
  const [departments, setDepartments] = useState<Department[]>([]);
  const [kpi, setKpi] = useState<AdminTicketKpi | null>(null);
  const [items, setItems] = useState<AdminTicketListItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [demoSampleSteps, setDemoSampleSteps] =
    useState<DemoSampleStep[]>(createDemoSampleSteps);
  const [isDemoSampleRunning, setIsDemoSampleRunning] = useState(false);
  const [demoSampleError, setDemoSampleError] = useState<string | null>(null);

  const [queueTab, setQueueTab] = useState<AdminQueueTab>("all");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [analysisStatus, setAnalysisStatus] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");

  useEffect(() => {
    let active = true;
    fetchDepartments()
      .then((list) => {
        if (active) setDepartments(list);
      })
      .catch(() => {
        // EXIT: Department dropdown stays with "全部部门" option if metadata fetch fails.
      });
    return () => {
      active = false;
    };
  }, []);

  const loadTickets = useCallback(
    async (filters: AdminTicketFilters) => {
      setIsLoading(true);
      setError(null);
      try {
        const response = await fetchAdminTickets(filters);
        setKpi(response.kpi);
        setItems(response.items);
      } catch (err) {
        if (isUnauthorized(err)) {
          router.replace(
            `/login?next=${encodeURIComponent(pathname || "/admin")}`,
          );
          return;
        }
        setError(adminErrorMessage(err, "加载工单列表失败，请稍后重试。"));
      } finally {
        setIsLoading(false);
      }
    },
    [pathname, router],
  );

  const currentFilters = useMemo<AdminTicketFilters>(
    () => ({
      status,
      priority,
      department_id: departmentId,
      analysis_status: analysisStatus,
      q: appliedQuery,
    }),
    [status, priority, departmentId, analysisStatus, appliedQuery],
  );
  const currentFiltersRef = useRef(currentFilters);
  useEffect(() => {
    currentFiltersRef.current = currentFilters;
  }, [currentFilters]);

  useEffect(() => {
    loadTickets(currentFilters);
  }, [currentFilters, loadTickets]);

  function handleQueueTabChange(nextTab: AdminQueueTab) {
    if (nextTab === "urgent") {
      setQueueTab("urgent");
      setPriority("高");
      return;
    }
    if (queueTab === "urgent" && priority === "高") {
      setPriority("");
    }
    setQueueTab(nextTab);
  }

  function handlePriorityChange(nextPriority: string) {
    setPriority(nextPriority);
    if (queueTab === "urgent" && nextPriority !== "高") {
      setQueueTab("all");
    }
  }

  function handleSearchSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAppliedQuery(searchInput.trim());
  }

  function handleResetFilters() {
    setQueueTab("all");
    setStatus("");
    setPriority("");
    setDepartmentId("");
    setAnalysisStatus("");
    setSearchInput("");
    setAppliedQuery("");
  }

  async function handleRunDemoSamples() {
    if (mode !== "demo" || isDemoSampleRunning || isDemoSampleRunActive()) {
      return;
    }

    setIsDemoSampleRunning(true);
    setDemoSampleError(null);
    try {
      const result = await runDemoSampleIntake({
        onProgress: (steps) =>
          setDemoSampleSteps(steps.map((step) => ({ ...step }))),
      });
      const notice = describeDemoSampleOutcome(result);
      if (notice) {
        setDemoSampleError(notice);
      }
    } catch (err) {
      // The runner reports intake failures in its result; an unexpected throw still surfaces.
      setDemoSampleError(
        err instanceof Error ? err.message : "示例提交未能启动。",
      );
    } finally {
      setIsDemoSampleRunning(false);
      await loadTickets(currentFiltersRef.current);
    }
  }

  const visibleItems = useMemo(
    () => filterItemsByQueue(items, queueTab),
    [items, queueTab],
  );

  function describeDemoSampleOutcome(result: DemoSampleRunResult): string | null {
    if (result.status === "completed") {
      return null;
    }
    const created = result.steps.flatMap((step) =>
      step.status === "succeeded" && step.ticketNo ? [step.ticketNo] : [],
    );
    // EXIT: A partial run keeps its real error; already-created tickets stay named.
    return created.length > 0
      ? `${result.error} 已创建：${created.join("、")}`
      : result.error;
  }

  const hasActiveFilters = Boolean(
    status ||
      priority ||
      departmentId ||
      analysisStatus ||
      appliedQuery ||
      queueTab !== "all",
  );
  const isEmptyDatabase = kpi !== null && kpi.total === 0 && !hasActiveFilters;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-celadon">
            Admin Workbench
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-ink-primary">
            工单管理工作台
          </h1>
          <p className="mt-1 text-sm text-ink-secondary">
            实时监控 AI 研判状态、部门路由分派与高优告警投递结果。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {recent && (
            <Link
              href={`/admin/tickets/${encodeURIComponent(recent)}`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#CBE0D5] bg-[#EDF4F0] px-3 py-2 text-xs font-medium text-[#3B6757] transition-colors hover:bg-[#E1EDE7] focus:outline-none focus:ring-2 focus:ring-celadon-ring"
              title="查看本标签页最近提交的工单"
            >
              <span>最近提交</span>
              <span className="font-mono font-semibold">{recent}</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          )}
          {mode === "demo" && (
            <Link className="btn-secondary" href="/admin/compare">
              <GitCompareArrows className="h-4 w-4 text-celadon" />
              <span>对比两张订单</span>
            </Link>
          )}
          <button
            type="button"
            onClick={() => loadTickets(currentFilters)}
            disabled={isLoading}
            className="btn-secondary"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
            <span>刷新数据</span>
          </button>
        </div>
      </div>

      <AdminKpiStrip kpi={kpi} />

      <section aria-label="工单筛选栏" className="editorial-card space-y-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline/80 pb-3.5">
          <div
            role="tablist"
            aria-label="工单队列视图"
            className="inline-flex flex-wrap items-center gap-1.5 rounded-lg bg-porcelain p-1"
          >
            {QUEUE_TABS.map((tab) => {
              const Icon = tab.icon;
              const isSelected = queueTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => handleQueueTabChange(tab.id)}
                  title={tab.description}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-celadon-ring ${
                    isSelected
                      ? "bg-white text-ink-primary shadow-sm ring-1 ring-hairline"
                      : "text-ink-secondary hover:text-ink-primary"
                  }`}
                >
                  <Icon
                    className={`h-3.5 w-3.5 ${
                      isSelected
                        ? tab.id === "urgent"
                          ? "text-[#9B3B33]"
                          : tab.id === "attention"
                            ? "text-[#8B641E]"
                            : "text-celadon"
                        : "text-ink-muted"
                    }`}
                  />
                  <span>{tab.label}</span>
                  {isSelected && !isLoading && (
                    <span className="rounded-full bg-stonewash px-1.5 py-0.5 text-[11px] font-semibold text-ink-secondary tabular-nums">
                      {visibleItems.length}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          <p className="text-xs text-ink-muted">
            {QUEUE_TABS.find((tab) => tab.id === queueTab)?.description}
          </p>
        </div>

        <form
          onSubmit={handleSearchSubmit}
          className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6"
        >
          <select
            aria-label="按处理状态筛选"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="editorial-select"
          >
            <option value="">全部状态</option>
            <option value="待处理">待处理</option>
            <option value="处理中">处理中</option>
            <option value="已解决">已解决</option>
          </select>

          <select
            aria-label="按优先级筛选"
            value={priority}
            onChange={(e) => handlePriorityChange(e.target.value)}
            className="editorial-select"
          >
            <option value="">全部优先级</option>
            <option value="高">高优先级</option>
            <option value="中">中优先级</option>
            <option value="低">低优先级</option>
          </select>

          <select
            aria-label="按所属部门筛选"
            value={departmentId}
            onChange={(e) => setDepartmentId(e.target.value)}
            className="editorial-select"
          >
            <option value="">全部部门</option>
            {departments.map((dept) => (
              <option key={dept.id} value={dept.id}>
                {dept.name}
              </option>
            ))}
          </select>

          <select
            aria-label="按分析状态筛选"
            value={analysisStatus}
            onChange={(e) => setAnalysisStatus(e.target.value)}
            className="editorial-select"
          >
            <option value="">全部分析状态</option>
            <option value="SUCCEEDED">分析完成</option>
            <option value="FAILED">分析失败</option>
            <option value="PENDING">待分析</option>
          </select>

          <div className="flex gap-2 sm:col-span-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" />
              <input
                type="text"
                aria-label="关键词搜索"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="搜索工单号、姓名、邮箱或正文…"
                className="editorial-input py-2 pl-9"
              />
            </div>
            <button type="submit" className="btn-primary px-4 py-2">
              检索
            </button>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={handleResetFilters}
                title="清空筛选"
                className="btn-secondary px-3 py-2"
              >
                <RotateCcw className="h-4 w-4" />
              </button>
            )}
          </div>
        </form>
      </section>

      {error && (
        <div
          role="alert"
          className="flex items-center gap-2.5 rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-sm text-[#9B3B33]"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {demoSampleError && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-sm text-[#9B3B33]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="font-medium">真实模型示例提交未完成</p>
            <p className="mt-1 text-xs leading-relaxed">{demoSampleError}</p>
          </div>
          <button
            type="button"
            onClick={() => setDemoSampleError(null)}
            aria-label="关闭示例提交提示"
            className="rounded-md p-1 text-[#9B3B33] transition-colors hover:bg-[#F3DCD8]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <AdminTicketTable
        items={visibleItems}
        isLoading={isLoading}
        isEmptyDatabase={isEmptyDatabase}
        mode={mode}
        demoSampleIntake={
          mode === "demo"
            ? {
                steps: demoSampleSteps,
                isRunning: isDemoSampleRunning,
                onRun: handleRunDemoSamples,
              }
            : null
        }
      />
    </div>
  );
}
