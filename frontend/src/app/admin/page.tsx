"use client";

import Link from "next/link";
import { usePublicConfig } from "@/lib/usePublicConfig";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AlertCircle, RefreshCw, RotateCcw, Search } from "lucide-react";
import { AdminKpiStrip } from "@/components/AdminKpiStrip";
import { AdminTicketTable } from "@/components/AdminTicketTable";
import { adminErrorMessage, isUnauthorized } from "@/lib/adminErrors";
import { fetchAdminTickets, fetchDepartments } from "@/lib/api";
import type {
  AdminTicketFilters,
  AdminTicketKpi,
  AdminTicketListItem,
  Department,
} from "@/lib/types";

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

  useEffect(() => {
    loadTickets({
      status,
      priority,
      department_id: departmentId,
      analysis_status: analysisStatus,
      q: appliedQuery,
    });
  }, [status, priority, departmentId, analysisStatus, appliedQuery, loadTickets]);

  function handleSearchSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAppliedQuery(searchInput.trim());
  }

  function handleResetFilters() {
    setStatus("");
    setPriority("");
    setDepartmentId("");
    setAnalysisStatus("");
    setSearchInput("");
    setAppliedQuery("");
  }

  const hasActiveFilters = Boolean(
    status || priority || departmentId || analysisStatus || appliedQuery,
  );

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

        <button
          type="button"
          onClick={() =>
            loadTickets({
              status,
              priority,
              department_id: departmentId,
              analysis_status: analysisStatus,
              q: appliedQuery,
            })
          }
          disabled={isLoading}
          className="btn-secondary"
        >
          <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} />
          <span>刷新数据</span>
        </button>
      </div>

      {recent && <p>本标签页最近提交：<Link className="text-celadon underline" href={`/admin/tickets/${encodeURIComponent(recent)}`}>{recent}</Link></p>}
      {mode === "demo" && <Link className="btn-secondary" href="/admin/compare">对比两张订单</Link>}
      <AdminKpiStrip kpi={kpi} />

      <section aria-label="工单筛选栏" className="editorial-card p-4 sm:p-5">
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
            onChange={(e) => setPriority(e.target.value)}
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
            <option value="SUCCEEDED">SUCCEEDED（成功）</option>
            <option value="FAILED">FAILED（失败）</option>
            <option value="PENDING">PENDING（待分析）</option>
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

      <AdminTicketTable items={items} isLoading={isLoading} />
    </div>
  );
}
