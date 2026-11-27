"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  FileCheck2,
  Loader2,
  MailCheck,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
} from "lucide-react";
import {
  AmbiguousTransportError,
  ApiError,
  createPublicTicket,
  generateSubmissionId,
  resendVerification,
} from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { extractOrderCandidates } from "@/lib/orderParser";
import type { CreateTicketPayload, PublicTicketView } from "@/lib/types";
import { usePublicConfig } from "@/lib/usePublicConfig";
import { StatusBadge } from "./Badges";

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

interface ReceiptState {
  ticket: PublicTicketView;
  submittedEmail: string;
  replayed: boolean;
}

interface ResendNotice {
  ticketNo: string;
  kind: "success" | "error";
  text: string;
}

interface CustomerSubmitFormProps {
  onGoToLookup: (ticketNo: string, email: string) => void;
}

export function CustomerSubmitForm({ onGoToLookup }: CustomerSubmitFormProps) {
  const mode = usePublicConfig();
  const isEnterprise = mode === "enterprise";

  const [submissionId, setSubmissionId] = useState<string>("");
  const [customerName, setCustomerName] = useState("");
  const [customerEmail, setCustomerEmail] = useState("");
  const [orderId, setOrderId] = useState("");
  const [description, setDescription] = useState("");
  const [confirmedOrderId, setConfirmedOrderId] = useState<string | null>(null);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [recoveryPayload, setRecoveryPayload] =
    useState<CreateTicketPayload | null>(null);
  const [recoveryNotice, setRecoveryNotice] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<ReceiptState | null>(null);
  const [copied, setCopied] = useState(false);
  const [isResending, setIsResending] = useState(false);
  const [resendNotice, setResendNotice] = useState<ResendNotice | null>(null);

  const candidates = useMemo(
    () => extractOrderCandidates(orderId, description),
    [orderId, description],
  );

  useEffect(() => {
    setSubmissionId((prev) => prev || generateSubmissionId());
  }, []);

  useEffect(() => {
    if (confirmedOrderId && !candidates.includes(confirmedOrderId)) {
      setConfirmedOrderId(null);
    }
  }, [candidates, confirmedOrderId]);

  const isLocked = isSubmitting || recoveryPayload !== null;

  function validateInputs(): string | null {
    const trimmedName = customerName.trim();
    if (trimmedName.length < 1 || trimmedName.length > 64) {
      return "请输入客户姓名（1–64 个字符）。";
    }
    const trimmedEmail = customerEmail.trim();
    if (
      trimmedEmail.length < 5 ||
      trimmedEmail.length > 128 ||
      !EMAIL_REGEX.test(trimmedEmail)
    ) {
      return "请输入有效的联系邮箱（5–128 个字符）。";
    }
    const trimmedOrder = orderId.trim();
    if (trimmedOrder.length > 32) {
      return "订单号长度不能超过 32 个字符。";
    }
    const trimmedDesc = description.trim();
    if (trimmedDesc.length < 5 || trimmedDesc.length > 2000) {
      return "问题描述需在 5–2000 个字符之间。";
    }
    return null;
  }

  function buildPayload(activeSubmissionId: string): CreateTicketPayload {
    const trimmedOrder = orderId.trim();
    const payload: CreateTicketPayload = {
      submission_id: activeSubmissionId,
      customer_name: customerName.trim(),
      customer_email: customerEmail.trim().toLowerCase(),
      description: description.trim(),
      order_id: trimmedOrder.length > 0 ? trimmedOrder : null,
      confirmed_order_id:
        candidates.length > 1 && confirmedOrderId ? confirmedOrderId : null,
    };
    return payload;
  }

  async function submitPayload(payload: CreateTicketPayload) {
    setIsSubmitting(true);
    setFormError(null);

    try {
      const result = await createPublicTicket(payload);
      setRecoveryPayload(null);
      setRecoveryNotice(null);
      sessionStorage.setItem("recentTicketNo", result.ticket.ticket_no);
      setReceipt({
        ticket: result.ticket,
        submittedEmail: payload.customer_email,
        replayed: result.replayed,
      });
    } catch (error) {
      if (error instanceof AmbiguousTransportError) {
        setRecoveryPayload(payload);
        setRecoveryNotice(error.message);
      } else if (error instanceof ApiError) {
        setFormError(error.detail);
      } else {
        setFormError("提交未能完成，请稍后重试。");
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isLocked) {
      return;
    }

    const validationError = validateInputs();
    if (validationError) {
      setFormError(validationError);
      return;
    }

    const activeSubmissionId = submissionId || generateSubmissionId();
    if (!submissionId) {
      setSubmissionId(activeSubmissionId);
    }

    const payload = buildPayload(activeSubmissionId);
    await submitPayload(payload);
  }

  async function handleRetrySameKey() {
    if (!recoveryPayload || isSubmitting) {
      return;
    }
    await submitPayload(recoveryPayload);
  }

  function handleStartFresh() {
    setRecoveryPayload(null);
    setRecoveryNotice(null);
    setFormError(null);
    setReceipt(null);
    setCopied(false);
    setResendNotice(null);
    setConfirmedOrderId(null);
    setSubmissionId(generateSubmissionId());
  }

  function handleNewTicketAfterReceipt() {
    setCustomerName("");
    setCustomerEmail("");
    setOrderId("");
    setDescription("");
    handleStartFresh();
  }

  async function handleCopyTicketNo(ticketNo: string) {
    try {
      await navigator.clipboard.writeText(ticketNo);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // EXIT: Clipboard API unavailable in non-secure context; ignore copy feedback.
    }
  }

  async function handleResendVerification() {
    if (!receipt || isResending) {
      return;
    }
    const ticketNo = receipt.ticket.ticket_no;
    setIsResending(true);
    setResendNotice(null);
    try {
      const result = await resendVerification(ticketNo, receipt.submittedEmail);
      setResendNotice({
        ticketNo,
        kind: "success",
        text:
          result.status === "already_verified"
            ? "该邮箱已完成验证，无需重复发送。"
            : "验证邮件已重新发送，请查收。",
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        setResendNotice({
          ticketNo,
          kind: "error",
          text: "验证邮件发送过于频繁，请稍后再试。",
        });
      } else if (err instanceof ApiError) {
        setResendNotice({ ticketNo, kind: "error", text: err.detail });
      } else {
        setResendNotice({
          ticketNo,
          kind: "error",
          text: "验证邮件发送失败，请稍后重试。",
        });
      }
    } finally {
      setIsResending(false);
    }
  }

  function useExamples() {
    if (isLocked || mode !== "demo") return null;
    function fill(payment: boolean) {
      setCustomerName("示例客户"); setCustomerEmail("demo@example.test");
      setOrderId(payment ? "A1002" : "");
      setDescription(payment ? "订单 A1002 疑似重复扣款，请协助核查。" : "请问如何使用产品的基础功能？");
      setConfirmedOrderId(null);
    }
    return <div className="mt-4 flex gap-2"><button type="button" className="btn-secondary" onClick={() => fill(false)}>普通咨询示例</button><button type="button" className="btn-secondary" onClick={() => fill(true)}>支付问题示例</button></div>;
  }

  if (receipt) {
    const { ticket, submittedEmail, replayed } = receipt;
    return (
      <div className="editorial-card p-6 sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-hairline pb-5">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]">
              <FileCheck2 className="h-5 w-5" strokeWidth={1.8} />
            </span>
            <div>
              <h2 className="text-lg font-semibold text-ink-primary">
                {replayed ? "已恢复原有工单回执" : "工单已受理"}
              </h2>
              <p className="mt-1 text-sm text-ink-secondary">
                {replayed
                  ? "系统识别到相同提交凭证，已为您直接返回原受理回执，未产生重复工单。"
                  : "您的服务请求已正式建单并进入处理队列。"}
              </p>
            </div>
          </div>
          <StatusBadge status={ticket.status} />
        </div>

        <div className="mt-6 rounded-xl border border-hairline bg-porcelain p-5">
          <div className="text-xs font-medium uppercase tracking-wider text-ink-muted">
            工单编号
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
            <span className="font-mono text-2xl font-semibold tracking-tight text-ink-primary tabular-nums">
              {ticket.ticket_no}
            </span>
            <button
              type="button"
              onClick={() => handleCopyTicketNo(ticket.ticket_no)}
              className="btn-secondary py-1.5 text-xs"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-celadon" />
                  <span className="text-celadon">已复制</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-ink-secondary" />
                  <span>复制编号</span>
                </>
              )}
            </button>
          </div>
        </div>

        <dl className="mt-6 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
          <div className="rounded-lg border border-hairline/70 bg-white px-4 py-3">
            <dt className="text-xs text-ink-muted">联系邮箱（本次提交）</dt>
            <dd className="mt-1 font-medium text-ink-primary">{submittedEmail}</dd>
          </div>
          <div className="rounded-lg border border-hairline/70 bg-white px-4 py-3">
            <dt className="text-xs text-ink-muted">关联订单号</dt>
            <dd className="mt-1 font-mono text-ink-primary tabular-nums">
              {ticket.order_id ?? "未填写"}
            </dd>
          </div>
          <div className="rounded-lg border border-hairline/70 bg-white px-4 py-3">
            <dt className="text-xs text-ink-muted">客户姓名</dt>
            <dd className="mt-1 text-ink-primary">{ticket.customer_name}</dd>
          </div>
          <div className="rounded-lg border border-hairline/70 bg-white px-4 py-3">
            <dt className="text-xs text-ink-muted">创建时间</dt>
            <dd className="mt-1 text-ink-primary tabular-nums">
              {formatDateTime(ticket.created_at)}
            </dd>
          </div>
        </dl>

        <div className="mt-5 rounded-lg border border-[#CBE0D5] bg-[#EDF4F0]/60 px-4 py-3 text-xs leading-relaxed text-[#3B6757]">
          温馨提示：请妥善保存上方<strong>工单编号</strong>与<strong>联系邮箱</strong>
          ，您可随时切换至「查询工单进度」查看处理状态与工作人员回复。
        </div>

        {isEnterprise && (
          <div className="mt-5 rounded-xl border border-hairline bg-stonewash/50 p-4">
            <div className="flex items-start gap-2.5">
              <MailCheck className="mt-0.5 h-4 w-4 shrink-0 text-celadon" />
              <div className="flex-1">
                <p className="text-sm font-medium text-ink-primary">
                  请验证您的联系邮箱
                </p>
                <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                  我们已向{" "}
                  <span className="font-medium text-ink-primary">
                    {submittedEmail}
                  </span>{" "}
                  发送验证邮件。点击邮件中的链接并确认后，客服重新分析此工单时才能读取该邮箱名下的订单与支付信息；未完成验证前这些信息不可用。
                </p>
                <div className="mt-3 flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    onClick={handleResendVerification}
                    disabled={isResending}
                    className="btn-secondary py-1.5 text-xs"
                  >
                    {isResending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <RefreshCw className="h-3.5 w-3.5" />
                    )}
                    <span>重发验证邮件</span>
                  </button>
                  {resendNotice?.ticketNo === ticket.ticket_no && (
                    <span
                      role={resendNotice.kind === "error" ? "alert" : "status"}
                      className={`text-xs ${
                        resendNotice.kind === "error"
                          ? "text-[#9B3B33]"
                          : "text-[#3B6757]"
                      }`}
                    >
                      {resendNotice.text}
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="mt-6 flex flex-wrap items-center justify-end gap-3 border-t border-hairline pt-5">
          <button
            type="button"
            onClick={() => onGoToLookup(ticket.ticket_no, submittedEmail)}
            className="btn-secondary"
          >
            查询该工单进度
          </button>
          <button
            type="button"
            onClick={handleNewTicketAfterReceipt}
            className="btn-primary"
          >
            提交新工单
          </button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="editorial-card p-6 sm:p-8" noValidate>
      <div className="border-b border-hairline pb-5">
        <h2 className="text-lg font-semibold text-ink-primary">填写工单信息</h2>
        <p className="mt-1 text-sm text-ink-secondary">
          请简要描述您遇到的问题，若涉及订单可填写单号，系统将自动分派给相应团队。
        </p>
      </div>

      {useExamples()}
      {recoveryPayload && recoveryNotice && (
        <div
          role="alert"
          className="mt-6 rounded-xl border border-[#EADAB7] bg-[#FAF4E6] p-4 text-sm text-[#8B641E]"
        >
          <div className="flex items-start gap-3">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0" />
            <div className="flex-1">
              <p className="font-medium">提交结果暂未确认（已保留防重复提交凭证）</p>
              <p className="mt-1 text-xs leading-relaxed opacity-90">
                {recoveryNotice}
              </p>
              <p className="mt-2 font-mono text-[11px] opacity-75 tabular-nums">
                当前凭证：{recoveryPayload.submission_id}
              </p>
              <div className="mt-3 flex flex-wrap gap-2.5">
                <button
                  type="button"
                  onClick={handleRetrySameKey}
                  disabled={isSubmitting}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#8B641E] px-3.5 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                >
                  {isSubmitting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  <span>使用原凭证重试</span>
                </button>
                <button
                  type="button"
                  onClick={handleStartFresh}
                  disabled={isSubmitting}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#EADAB7] bg-white px-3.5 py-1.5 text-xs font-medium text-[#8B641E] transition-colors hover:bg-white/80 disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>放弃并新建工单</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {formError && (
        <div
          role="alert"
          className="mt-6 flex items-start gap-2.5 rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-sm text-[#9B3B33]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="flex-1">
            <span>{formError}</span>
          </div>
        </div>
      )}

      <div className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2">
        <div>
          <label
            htmlFor="customer_name"
            className="mb-1.5 block text-sm font-medium text-ink-primary"
          >
            客户姓名 <span className="text-[#9B3B33]">*</span>
          </label>
          <input
            id="customer_name"
            type="text"
            maxLength={64}
            required
            disabled={isLocked}
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            placeholder="例如：林先生 / Alice"
            className="editorial-input"
          />
        </div>

        <div>
          <label
            htmlFor="customer_email"
            className="mb-1.5 block text-sm font-medium text-ink-primary"
          >
            联系邮箱 <span className="text-[#9B3B33]">*</span>
          </label>
          <input
            id="customer_email"
            type="email"
            maxLength={128}
            required
            disabled={isLocked}
            value={customerEmail}
            onChange={(e) => setCustomerEmail(e.target.value)}
            placeholder="name@example.com"
            className="editorial-input"
          />
        </div>
      </div>

      <div className="mt-5">
        <label
          htmlFor="order_id"
          className="mb-1.5 flex items-center justify-between text-sm font-medium text-ink-primary"
        >
          <span>订单号（可选）</span>
          <span className="text-xs font-normal text-ink-muted">
            如 A1001，留空时将从正文中自动识别
          </span>
        </label>
        <input
          id="order_id"
          type="text"
          maxLength={32}
          disabled={isLocked}
          value={orderId}
          onChange={(e) => setOrderId(e.target.value)}
          placeholder="例如：A1002"
          className="editorial-input font-mono"
        />
      </div>

      <div className="mt-5">
        <label
          htmlFor="description"
          className="mb-1.5 flex items-center justify-between text-sm font-medium text-ink-primary"
        >
          <span>
            问题描述 <span className="text-[#9B3B33]">*</span>
          </span>
          <span className="text-xs font-normal text-ink-muted tabular-nums">
            {description.trim().length} / 2000
          </span>
        </label>
        <textarea
          id="description"
          rows={5}
          maxLength={2000}
          required
          disabled={isLocked}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="请详细描述您遇到的问题、报错现象或订单情况（不少于 5 个字符）…"
          className="editorial-input resize-y leading-relaxed"
        />
      </div>

      {candidates.length > 1 && (
        <div className="mt-5 rounded-xl border border-celadon-ring bg-celadon-wash/60 p-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-ink-primary">
              检测到多个订单号，请确认本次重点核查的单号
            </h3>
            {confirmedOrderId && !isLocked && (
              <button
                type="button"
                onClick={() => setConfirmedOrderId(null)}
                className="text-xs text-celadon underline underline-offset-2 hover:text-celadon-hover"
              >
                清除选择
              </button>
            )}
          </div>
          <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
            系统识别到多个候选单号。选择其中一个可加快自动化核查；若暂不确定涉及哪一笔，也可不选择直接提交，客服将与您进一步确认。
          </p>
          <div className="mt-3 flex flex-wrap gap-2" role="radiogroup" aria-label="候选订单号">
            {candidates.map((candidate) => {
              const selected = confirmedOrderId === candidate;
              return (
                <button
                  key={candidate}
                  type="button"
                  disabled={isLocked}
                  role="radio"
                  aria-checked={selected}
                  onClick={() =>
                    setConfirmedOrderId(selected ? null : candidate)
                  }
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 font-mono text-xs font-medium transition-colors tabular-nums ${
                    selected
                      ? "border-celadon bg-celadon text-white"
                      : "border-hairline bg-white text-ink-primary hover:border-celadon-ring hover:bg-white"
                  }`}
                >
                  {selected && <Check className="h-3 w-3" />}
                  <span>{candidate}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-between gap-4 border-t border-hairline pt-5">
        <span className="font-mono text-[11px] text-ink-muted tabular-nums">
          提交凭证：{submissionId ? `${submissionId.slice(0, 8)}…` : "…"}
        </span>
        <button
          type="submit"
          disabled={isLocked}
          className="btn-primary min-w-[140px]"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>正在提交处理…</span>
            </>
          ) : (
            <>
              <Send className="h-4 w-4" />
              <span>提交工单</span>
            </>
          )}
        </button>
      </div>
    </form>
  );
}
