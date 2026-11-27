"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  BadgeCheck,
  CheckCircle2,
  Eye,
  Loader2,
  Lock,
  MailWarning,
  RefreshCw,
  Save,
  Sparkles,
  Wand2,
} from "lucide-react";
import { AiTriagePipeline } from "@/components/AiTriagePipeline";
import {
  AnalysisBadge,
  NotificationBadge,
  PriorityBadge,
  StatusBadge,
} from "@/components/Badges";
import { FeishuAlertPanel } from "@/components/FeishuAlertPanel";
import { TicketAuditTimeline } from "@/components/TicketAuditTimeline";
import { UnknownRetryModal } from "@/components/UnknownRetryModal";
import { adminErrorMessage, isUnauthorized } from "@/lib/adminErrors";
import {
  ApiError,
  fetchAdminTicketDetail,
  fetchDepartments,
  patchAdminTicket,
  retryTicketNotification,
  streamReanalyzeTicket,
} from "@/lib/api";
import { formatDateTime, formatOrderSource } from "@/lib/format";
import {
  createInitialLiveTriageState,
  reduceLiveTriageEvent,
  type LiveTriageState,
} from "@/lib/liveTriagePipeline";
import type { ReanalysisSseEvent } from "@/lib/sseStream";
import type {
  AdminTicketDetail,
  Department,
  PatchTicketPayload,
  TicketStatus,
} from "@/lib/types";
import { usePublicConfig } from "@/lib/usePublicConfig";

export default function AdminTicketDetailPage() {
  const mode = usePublicConfig();
  const params = useParams<{ ticket_no: string }>();
  const ticketNo = decodeURIComponent(params.ticket_no ?? "");
  const router = useRouter();
  const pathname = usePathname();

  const [detail, setDetail] = useState<AdminTicketDetail | null>(null);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const [statusInput, setStatusInput] = useState<TicketStatus>("待处理");
  const [departmentInput, setDepartmentInput] = useState("");
  const [assigneeInput, setAssigneeInput] = useState("");
  const [publicReplyInput, setPublicReplyInput] = useState("");
  const [draftAdoptedNotice, setDraftAdoptedNotice] = useState(false);

  const [isSavingStatus, setIsSavingStatus] = useState(false);
  const [isSavingRouting, setIsSavingRouting] = useState(false);
  const [isSavingReply, setIsSavingReply] = useState(false);
  const [isReanalyzing, setIsReanalyzing] = useState(false);
  const [liveState, setLiveState] = useState<LiveTriageState | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const [isRetryingNotify, setIsRetryingNotify] = useState(false);
  const [unknownModalOpen, setUnknownModalOpen] = useState(false);
  const [isRedirectingToLogin, setIsRedirectingToLogin] = useState(false);
  const [receiverRefreshToken, setReceiverRefreshToken] = useState(0);
  const [receiverCount, setReceiverCount] = useState<number | null>(null);

  const redirectToLogin = useCallback(() => {
    setIsRedirectingToLogin(true);
    router.replace(
      `/login?next=${encodeURIComponent(pathname || `/admin/tickets/${ticketNo}`)}`,
    );
  }, [pathname, router, ticketNo]);

  const syncFormState = useCallback((next: AdminTicketDetail) => {
    setDetail(next);
    setStatusInput(next.status);
    setDepartmentInput(next.department_id ?? "");
    setAssigneeInput(next.assignee_name ?? "");
    setPublicReplyInput(next.public_reply ?? "");
    setDraftAdoptedNotice(false);
  }, []);

  const loadDetail = useCallback(async () => {
    if (!ticketNo) return;
    setIsLoading(true);
    setPageError(null);
    try {
      const [ticketData, deptList] = await Promise.all([
        fetchAdminTicketDetail(ticketNo),
        fetchDepartments().catch(() => {
          // EXIT: Department lookup failure falls back to an empty list; existing ticket assignment remains visible.
          return [] as Department[];
        }),
      ]);
      syncFormState(ticketData);
      setDepartments(deptList);
      setReceiverRefreshToken((prev) => prev + 1);
    } catch (err) {
      if (isUnauthorized(err)) {
        redirectToLogin();
        return;
      }
      setPageError(adminErrorMessage(err, "加载工单详情失败。"));
    } finally {
      setIsLoading(false);
    }
  }, [redirectToLogin, ticketNo, syncFormState]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
      streamAbortRef.current = null;
    };
  }, [ticketNo]);

  async function handleSaveStatus() {
    if (!detail || isSavingStatus || isSavingReply) return;
    setIsSavingStatus(true);
    setActionBanner(null);
    try {
      const updated = await patchAdminTicket(detail.ticket_no, {
        status: statusInput,
      });
      syncFormState(updated);
      setActionBanner({
        type: "success",
        text: `处理状态已更新为「${updated.status}」。`,
      });
    } catch (err) {
      if (isUnauthorized(err)) {
        redirectToLogin();
        return;
      }
      setActionBanner({
        type: "error",
        text: adminErrorMessage(err, "状态更新失败。"),
      });
    } finally {
      setIsSavingStatus(false);
    }
  }

  async function handleSaveRouting() {
    if (!detail || isSavingRouting) return;
    const payload: PatchTicketPayload = {};
    if (departmentInput) {
      payload.department_id = departmentInput;
    }
    const trimmedAssignee = assigneeInput.trim();
    if (trimmedAssignee) {
      payload.assignee_name = trimmedAssignee;
    }
    if (Object.keys(payload).length === 0) {
      setActionBanner({
        type: "error",
        text: "请至少选择一个部门或填写负责人姓名后再保存。",
      });
      return;
    }

    setIsSavingRouting(true);
    setActionBanner(null);
    try {
      const updated = await patchAdminTicket(detail.ticket_no, payload);
      syncFormState(updated);
      setActionBanner({
        type: "success",
        text: "部门与负责人改派已保存（未重复触发通知）。",
      });
    } catch (err) {
      if (isUnauthorized(err)) {
        redirectToLogin();
        return;
      }
      setActionBanner({
        type: "error",
        text: adminErrorMessage(err, "改派保存失败。"),
      });
    } finally {
      setIsSavingRouting(false);
    }
  }

  function handleFillDefaultAssignee() {
    const matched = departments.find((d) => d.id === departmentInput);
    if (matched) {
      setAssigneeInput(matched.default_assignee);
    }
  }

  function handleAdoptAiDraft() {
    if (!detail?.ai_suggestion) return;
    setPublicReplyInput(detail.ai_suggestion);
    setDraftAdoptedNotice(true);
  }

  async function handleSavePublicReply() {
    if (!detail || isSavingReply || isSavingStatus) return;
    setIsSavingReply(true);
    setActionBanner(null);
    const shouldSyncStatus = statusInput !== detail.status;
    const payload: PatchTicketPayload = shouldSyncStatus
      ? { public_reply: publicReplyInput, status: statusInput }
      : { public_reply: publicReplyInput };

    try {
      const updated = await patchAdminTicket(detail.ticket_no, payload);
      syncFormState(updated);
      setActionBanner({
        type: "success",
        text: shouldSyncStatus
          ? `公开回复已发布，并将处理状态同步为「${updated.status}」。`
          : "公开回复已发布，客户查询接口已即时生效。",
      });
    } catch (err) {
      if (isUnauthorized(err)) {
        redirectToLogin();
        return;
      }
      setActionBanner({
        type: "error",
        text: adminErrorMessage(err, "公开回复发布失败。"),
      });
    } finally {
      setIsSavingReply(false);
    }
  }

  const refreshDemoInbox = useCallback(() => {
    if (mode === "demo") {
      setReceiverRefreshToken((prev) => prev + 1);
    }
  }, [mode]);

  function applyTerminalStreamEvent(
    event: Extract<ReanalysisSseEvent, { event: "completed" | "failed" }>,
  ) {
    syncFormState(event.data.detail);
    setLiveState(null);
    setIsReanalyzing(false);
    refreshDemoInbox();
    if (event.event === "completed") {
      setActionBanner({
        type: "success",
        text: "已完成新一轮 AI 分析与快照更新。",
      });
      return;
    }
    const hasRetained = Boolean(event.data.detail.ai_summary);
    const reason =
      event.data.error_message ||
      event.data.detail.analysis_error ||
      "模型或工具调用异常";
    setActionBanner({
      type: "error",
      text: hasRetained
        ? `重新分析未能完成：${reason}（已保留原有生效快照）。`
        : `重新分析未能完成：${reason}。`,
    });
  }

  async function reconcileTicketAfterInterruption(
    ticketKey: string,
  ): Promise<boolean> {
    try {
      const refreshed = await fetchAdminTicketDetail(ticketKey);
      syncFormState(refreshed);
      refreshDemoInbox();
      return false;
    } catch (refreshErr) {
      // EXIT: Secondary refresh failure after interruption; caller surfaces primary notice unless 401.
      if (isUnauthorized(refreshErr)) {
        redirectToLogin();
        return true;
      }
      return false;
    }
  }

  async function handleReanalyzeStreamError(
    err: unknown,
    controller: AbortController,
    ticketKey: string,
  ) {
    if (
      controller.signal.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      // EXIT: Stream aborted cleanly on unmount or superseded request.
      return;
    }
    setLiveState(null);
    if (isUnauthorized(err)) {
      redirectToLogin();
      return;
    }
    const skipRefresh =
      err instanceof ApiError && (err.status === 403 || err.status === 404);
    if (!skipRefresh && (await reconcileTicketAfterInterruption(ticketKey))) {
      return;
    }
    const fallbackMsg =
      err instanceof ApiError && err.status === 409
        ? "当前已有正在进行的分析任务（409），请稍候再试。"
        : "重新分析请求失败。";
    setActionBanner({
      type: "error",
      text: adminErrorMessage(err, fallbackMsg),
    });
  }

  async function handleReanalyze() {
    if (!detail || isReanalyzing || detail.analysis_status === "PENDING") return;

    streamAbortRef.current?.abort();
    const controller = new AbortController();
    streamAbortRef.current = controller;

    setIsReanalyzing(true);
    setActionBanner(null);
    setLiveState(createInitialLiveTriageState(detail));

    let terminalHandled = false;
    try {
      const result = await streamReanalyzeTicket(detail.ticket_no, {
        signal: controller.signal,
        onEvent: (event) => {
          if (controller.signal.aborted) return;
          setLiveState((prev) =>
            prev ? reduceLiveTriageEvent(prev, event) : prev,
          );
          if (event.event === "completed" || event.event === "failed") {
            terminalHandled = true;
            applyTerminalStreamEvent(event);
          }
        },
      });

      if (
        !controller.signal.aborted &&
        !terminalHandled &&
        !result.sawTerminalEvent
      ) {
        // EXIT: Stream closed without terminal completed/failed frame; reconcile persisted state.
        setLiveState(null);
        const redirected = await reconcileTicketAfterInterruption(
          detail.ticket_no,
        );
        if (!redirected) {
          setActionBanner({
            type: "error",
            text: "实时分析流连接意外中断，已刷新当前工单状态，请确认分析结果。",
          });
        }
      }
    } catch (err) {
      await handleReanalyzeStreamError(err, controller, detail.ticket_no);
    } finally {
      if (streamAbortRef.current === controller) {
        streamAbortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setIsReanalyzing(false);
      }
    }
  }

  async function executeNotificationRetry(confirmUnknown: boolean) {
    if (!detail || isRetryingNotify) return;
    setIsRetryingNotify(true);
    setActionBanner(null);
    try {
      const expectedAttemptId =
        detail.current_notification_attempt_id ??
        detail.notification_attempts[0]?.id ??
        null;
      const updated = await retryTicketNotification(detail.ticket_no, {
        confirm_unknown: confirmUnknown,
        expected_attempt_id: expectedAttemptId,
      });
      syncFormState(updated);
      setReceiverRefreshToken((prev) => prev + 1);
      setUnknownModalOpen(false);
      if (updated.notification_status === "SENT") {
        setActionBanner({
          type: "success",
          text: "紧急通知重发已确认送达（SENT），状态已永久锁定。",
        });
      } else {
        setActionBanner({
          type: "error",
          text: `通知重试结果：${updated.notification_status}${
            updated.notification_error ? `（${updated.notification_error}）` : ""
          }`,
        });
      }
    } catch (err) {
      setUnknownModalOpen(false);
      if (isUnauthorized(err)) {
        redirectToLogin();
        return;
      }
      setActionBanner({
        type: "error",
        text: adminErrorMessage(err, "通知重试失败。"),
      });
    } finally {
      setIsRetryingNotify(false);
    }
  }

  function handleClickRetryNotification() {
    if (!detail) return;
    if (detail.notification_status === "UNKNOWN") {
      setUnknownModalOpen(true);
      return;
    }
    executeNotificationRetry(false);
  }

  if (isLoading || isRedirectingToLogin) {
    return (
      <div className="editorial-card flex items-center justify-center gap-2.5 py-20 text-sm text-ink-secondary">
        <Loader2 className="h-4 w-4 animate-spin text-celadon" />
        <span>正在加载工单详情…</span>
      </div>
    );
  }

  if (pageError || !detail) {
    return (
      <div className="space-y-4">
        <Link
          href="/admin"
          className="inline-flex items-center gap-1.5 text-sm text-celadon hover:text-celadon-hover"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>返回工单列表</span>
        </Link>
        <div className="editorial-card flex items-center gap-2.5 border-[#EED0CB] bg-[#FBF0EE] p-6 text-sm text-[#9B3B33]">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>{pageError ?? "未找到指定工单。"}</span>
        </div>
      </div>
    );
  }

  const canRetryNotification =
    detail.ai_priority === "高" &&
    (detail.notification_status === "FAILED" ||
      detail.notification_status === "UNKNOWN");
  const isAnalysisRunning =
    isReanalyzing || detail.analysis_status === "PENDING";
  const resolvedAttemptId =
    detail.current_notification_attempt_id ??
    detail.notification_attempts[0]?.id ??
    null;
  const hasAdoptableSuggestion = Boolean(detail.ai_suggestion?.trim());
  const replyWillSyncStatus = statusInput !== detail.status;
  const replySubmitLabel = replyWillSyncStatus
    ? detail.public_reply
      ? `更新回复并同步为「${statusInput}」`
      : `发布回复并同步为「${statusInput}」`
    : detail.public_reply
      ? "更新公开回复"
      : "发布公开回复";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-2">
          <Link
            href="/admin"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-secondary hover:text-celadon"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>返回工单管理列表</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-2xl font-semibold tracking-tight text-ink-primary tabular-nums">
              {detail.ticket_no}
            </h1>
            <StatusBadge status={detail.status} />
            <PriorityBadge priority={detail.ai_priority} />
            <AnalysisBadge status={detail.analysis_status} />
            <NotificationBadge status={detail.notification_status} />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={loadDetail}
            disabled={isLoading}
            className="btn-secondary"
          >
            <RefreshCw className="h-4 w-4" />
            <span>刷新</span>
          </button>
          <button
            type="button"
            onClick={handleReanalyze}
            disabled={isAnalysisRunning}
            className="btn-primary"
          >
            {isAnalysisRunning ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>分析执行中…</span>
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" />
                <span>重新分析</span>
              </>
            )}
          </button>
        </div>
      </div>

      {actionBanner && (
        <div
          role="status"
          className={`flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm ${
            actionBanner.type === "success"
              ? "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]"
              : "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]"
          }`}
        >
          {actionBanner.type === "success" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{actionBanner.text}</span>
        </div>
      )}

      {detail.analysis_status === "FAILED" && detail.analysis_error && (
        <div
          role="alert"
          className="rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-xs leading-relaxed text-[#9B3B33]"
        >
          <strong>最近一次 AI 分析失败：</strong>
          {detail.analysis_error}
          {detail.ai_summary
            ? "（下方仍为您保留上一次成功分析的生效快照。）"
            : ""}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          <section aria-label="客户信息与订单溯源" className="editorial-card p-6">
            <h2 className="border-b border-hairline pb-3 text-base font-semibold text-ink-primary">
              客户诉求与订单溯源
            </h2>

            <dl className="mt-4 grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div className="rounded-lg border border-hairline/70 bg-porcelain px-3.5 py-2.5">
                <dt className="text-xs text-ink-muted">客户姓名</dt>
                <dd className="mt-0.5 font-medium text-ink-primary">
                  {detail.customer_name}
                </dd>
              </div>
              <div className="rounded-lg border border-hairline/70 bg-porcelain px-3.5 py-2.5">
                <dt className="text-xs text-ink-muted">联系邮箱</dt>
                <dd className="mt-0.5 text-ink-primary">
                  {detail.customer_email}
                </dd>
              </div>
              <div className="rounded-lg border border-hairline/70 bg-porcelain px-3.5 py-2.5">
                <dt className="text-xs text-ink-muted">创建时间</dt>
                <dd className="mt-0.5 font-mono text-xs text-ink-primary tabular-nums">
                  {formatDateTime(detail.created_at)}
                </dd>
              </div>
              <div className="rounded-lg border border-hairline/70 bg-porcelain px-3.5 py-2.5">
                <dt className="text-xs text-ink-muted">更新时间</dt>
                <dd className="mt-0.5 font-mono text-xs text-ink-primary tabular-nums">
                  {formatDateTime(detail.updated_at)}
                </dd>
              </div>
            </dl>

            {mode === "enterprise" && (
              <div
                className={`mt-4 rounded-xl border p-4 ${
                  detail.verified_email
                    ? "border-[#CBE0D5] bg-[#EDF4F0]/60"
                    : "border-[#EADAB7] bg-[#FAF4E6]"
                }`}
              >
                <div className="flex items-start gap-2.5">
                  {detail.verified_email ? (
                    <BadgeCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#3B6757]" />
                  ) : (
                    <MailWarning className="mt-0.5 h-4 w-4 shrink-0 text-[#8B641E]" />
                  )}
                  <div className="text-xs leading-relaxed text-ink-secondary">
                    <div
                      className={`font-medium ${
                        detail.verified_email
                          ? "text-[#3B6757]"
                          : "text-[#8B641E]"
                      }`}
                    >
                      {detail.verified_email
                        ? "邮箱所有权已验证"
                        : "邮箱所有权未验证"}
                    </div>
                    {detail.verified_email ? (
                      <p className="mt-1">
                        已验证邮箱：
                        <span className="font-medium text-ink-primary">
                          {detail.verified_email}
                        </span>
                        {detail.email_verified_at
                          ? ` · 验证时间：${formatDateTime(detail.email_verified_at)}`
                          : ""}
                      </p>
                    ) : (
                      <p className="mt-1">
                        客户尚未通过验证邮件确认邮箱所有权。重新分析无法读取该工单的订单与支付事实；请客户在提交邮箱中完成验证后再触发分析。
                      </p>
                    )}
                  </div>
                </div>
              </div>
            )}

            <div className="mt-4 rounded-xl border border-hairline bg-stonewash/50 p-4">
              <div className="text-xs font-medium uppercase tracking-wider text-ink-secondary">
                订单号解析溯源（Order Provenance）
              </div>
              <dl className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                <div>
                  <dt className="text-ink-muted">表单提交单号</dt>
                  <dd className="mt-1 font-mono font-medium text-ink-primary tabular-nums">
                    {detail.submitted_order_id ?? "未填写"}
                  </dd>
                </div>
                <div>
                  <dt className="text-ink-muted">生效查询单号</dt>
                  <dd className="mt-1 font-mono font-semibold text-celadon tabular-nums">
                    {detail.effective_order_id ?? "无"}
                  </dd>
                  <div className="mt-0.5 text-[11px] text-ink-secondary">
                    来源：{formatOrderSource(detail.order_source)}
                  </div>
                </div>
                <div>
                  <dt className="text-ink-muted">识别候选单号</dt>
                  <dd className="mt-1 flex flex-wrap gap-1">
                    {detail.order_candidates.length > 0 ? (
                      detail.order_candidates.map((cand) => (
                        <span
                          key={cand}
                          className="rounded border border-hairline bg-white px-2 py-0.5 font-mono text-[11px] text-ink-primary tabular-nums"
                        >
                          {cand}
                        </span>
                      ))
                    ) : (
                      <span className="text-ink-muted">无</span>
                    )}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="mt-4">
              <div className="text-xs font-medium text-ink-muted">
                原始问题描述
              </div>
              <p className="mt-1.5 whitespace-pre-wrap rounded-xl border border-hairline bg-porcelain p-4 text-sm leading-relaxed text-ink-primary">
                {detail.description}
              </p>
            </div>
          </section>

          <AiTriagePipeline
            detail={detail}
            variant="full"
            isRunning={isAnalysisRunning}
            receiverCount={mode === "demo" ? receiverCount : null}
            liveState={liveState}
          />

          <section
            aria-label="当前生效 AI 研判快照"
            className="editorial-card border-hairline bg-stonewash/30 p-6"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
              <div>
                <h2 className="text-base font-semibold text-ink-primary">
                  当前生效 AI 研判结果
                </h2>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  内部 AI 处理建议 · 仅管理端可见（绝不暴露给客户）
                </p>
              </div>
              <span className="inline-flex items-center gap-1 rounded-full border border-hairline bg-white px-2.5 py-0.5 text-[11px] font-medium text-slatepill">
                <Lock className="h-3 w-3" />
                仅限内部
              </span>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div className="rounded-lg border border-hairline bg-white px-3.5 py-2.5">
                <div className="text-xs text-ink-muted">AI 分类</div>
                <div className="mt-1 font-medium text-ink-primary">
                  {detail.ai_category ?? "暂无"}
                </div>
              </div>
              <div className="rounded-lg border border-hairline bg-white px-3.5 py-2.5">
                <div className="text-xs text-ink-muted">AI 优先级</div>
                <div className="mt-1">
                  <PriorityBadge priority={detail.ai_priority} />
                </div>
              </div>
            </div>

            <div className="mt-4 space-y-3">
              <div>
                <div className="text-xs font-medium text-ink-muted">问题摘要</div>
                <p className="mt-1 rounded-lg border border-hairline bg-white p-3.5 text-sm leading-relaxed text-ink-primary">
                  {detail.ai_summary ?? "暂无生效摘要"}
                </p>
              </div>
              <div>
                <div className="text-xs font-medium text-ink-muted">
                  内部处理建议（AI Suggestion）
                </div>
                <p className="mt-1 whitespace-pre-wrap rounded-lg border border-hairline bg-white p-3.5 text-sm leading-relaxed text-ink-primary">
                  {detail.ai_suggestion ?? "暂无处理建议"}
                </p>
              </div>
            </div>
          </section>
        </div>

        <div className="space-y-6 lg:col-span-5">
          <section aria-label="工单流转与分派" className="editorial-card p-6">
            <h2 className="border-b border-hairline pb-3 text-base font-semibold text-ink-primary">
              处置操作台
            </h2>

            <div className="mt-4 space-y-5">
              <div>
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-celadon">
                    <Eye className="h-3.5 w-3.5" />
                    <span>对外公开回复 · 客户可见</span>
                  </span>
                  {detail.public_reply_at && (
                    <span className="font-mono text-[11px] text-ink-muted tabular-nums">
                      发布于 {formatDateTime(detail.public_reply_at)}
                    </span>
                  )}
                </div>

                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={handleAdoptAiDraft}
                    disabled={!hasAdoptableSuggestion}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-celadon-ring bg-celadon-wash/70 px-3 py-1.5 text-xs font-medium text-celadon transition-colors hover:bg-celadon-wash disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Wand2 className="h-3.5 w-3.5" />
                    <span>参考 AI 建议生成回复草稿</span>
                  </button>
                  {!hasAdoptableSuggestion && (
                    <span className="text-[11px] text-ink-muted">
                      暂无可引用的 AI 建议
                    </span>
                  )}
                </div>

                {draftAdoptedNotice && (
                  <p
                    role="status"
                    className="mb-2 rounded-lg border border-[#CBE0D5] bg-[#EDF4F0]/75 px-3 py-1.5 text-xs text-[#3B6757]"
                  >
                    已将内部 AI 建议填入编辑框，请按需修改后再面向客户发布。
                  </p>
                )}

                <textarea
                  rows={5}
                  value={publicReplyInput}
                  onChange={(e) => setPublicReplyInput(e.target.value)}
                  placeholder="撰写面向客户的公开处理回复（保存后客户查询页面立即可见）…"
                  className="editorial-input resize-y border-celadon-ring/80 bg-celadon-wash/25 leading-relaxed"
                />

                <div className="mt-2.5 flex flex-col gap-2 rounded-lg border border-hairline bg-porcelain/70 p-2.5 sm:flex-row sm:items-center sm:justify-between">
                  <label
                    htmlFor="reply_sync_status"
                    className="shrink-0 text-xs text-ink-secondary"
                  >
                    发布时同步状态
                  </label>
                  <select
                    id="reply_sync_status"
                    aria-label="发布回复同步状态"
                    value={statusInput}
                    onChange={(e) =>
                      setStatusInput(e.target.value as TicketStatus)
                    }
                    className="editorial-select flex-1 py-1.5 text-xs"
                  >
                    <option value="待处理">待处理</option>
                    <option value="处理中">处理中</option>
                    <option value="已解决">已解决</option>
                  </select>
                </div>

                <button
                  type="button"
                  onClick={handleSavePublicReply}
                  disabled={isSavingReply || isSavingStatus}
                  className="btn-primary mt-2.5 w-full"
                >
                  {isSavingReply ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Save className="h-4 w-4" />
                  )}
                  <span>{replySubmitLabel}</span>
                </button>
              </div>

              <div className="border-t border-hairline pt-4">
                <label
                  htmlFor="detail_status"
                  className="mb-1.5 block text-xs font-medium text-ink-secondary"
                >
                  仅调整处理状态（不修改公开回复，支持双向修正）
                </label>
                <div className="flex gap-2">
                  <select
                    id="detail_status"
                    value={statusInput}
                    onChange={(e) =>
                      setStatusInput(e.target.value as TicketStatus)
                    }
                    className="editorial-select flex-1"
                  >
                    <option value="待处理">待处理</option>
                    <option value="处理中">处理中</option>
                    <option value="已解决">已解决</option>
                  </select>
                  <button
                    type="button"
                    onClick={handleSaveStatus}
                    disabled={isSavingStatus || isSavingReply}
                    className="btn-secondary"
                  >
                    {isSavingStatus ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Save className="h-4 w-4" />
                    )}
                    <span>更新状态</span>
                  </button>
                </div>
              </div>

              <div className="border-t border-hairline pt-4">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-medium text-ink-secondary">
                    部门与负责人（独立改派，不篡改 AI 分类）
                  </span>
                  {detail.assignee_overridden && (
                    <span className="rounded bg-celadon-wash px-2 py-0.5 text-[10px] font-medium text-celadon">
                      人工已指定
                    </span>
                  )}
                </div>

                <div className="space-y-3">
                  <div>
                    <label
                      htmlFor="detail_department"
                      className="mb-1 block text-xs text-ink-muted"
                    >
                      负责部门
                    </label>
                    <select
                      id="detail_department"
                      value={departmentInput}
                      onChange={(e) => setDepartmentInput(e.target.value)}
                      className="editorial-select w-full"
                    >
                      <option value="">未分配部门</option>
                      {departments.map((dept) => (
                        <option key={dept.id} value={dept.id}>
                          {dept.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <div className="mb-1 flex items-center justify-between">
                      <label
                        htmlFor="detail_assignee"
                        className="text-xs text-ink-muted"
                      >
                        负责人
                      </label>
                      {departmentInput && (
                        <button
                          type="button"
                          onClick={handleFillDefaultAssignee}
                          className="text-[11px] text-celadon hover:underline"
                        >
                          填入部门默认负责人
                        </button>
                      )}
                    </div>
                    <input
                      id="detail_assignee"
                      type="text"
                      value={assigneeInput}
                      onChange={(e) => setAssigneeInput(e.target.value)}
                      placeholder="输入负责人姓名"
                      className="editorial-input py-2"
                    />
                  </div>

                  <button
                    type="button"
                    onClick={handleSaveRouting}
                    disabled={isSavingRouting}
                    className="btn-secondary w-full"
                  >
                    {isSavingRouting ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Save className="h-4 w-4" />
                    )}
                    <span>保存部门与负责人改派</span>
                  </button>
                </div>
              </div>
            </div>
          </section>

          <FeishuAlertPanel
            detail={detail}
            mode={mode}
            canRetry={canRetryNotification}
            isRetrying={isRetryingNotify}
            onClickRetry={handleClickRetryNotification}
            refreshToken={receiverRefreshToken}
            onReceiverCountChange={setReceiverCount}
          />
        </div>
      </div>

      <TicketAuditTimeline
        runs={detail.analysis_runs}
        attempts={detail.notification_attempts}
        events={detail.ticket_events}
      />

      <UnknownRetryModal
        open={unknownModalOpen}
        attemptId={resolvedAttemptId}
        isSubmitting={isRetryingNotify}
        onCancel={() => setUnknownModalOpen(false)}
        onConfirm={() => executeNotificationRetry(true)}
      />
    </div>
  );
}
