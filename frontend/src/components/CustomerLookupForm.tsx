"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Check, Clock, Loader2, MessageSquare, Search } from "lucide-react";
import { ApiError, lookupPublicTicket } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { formatPublicOrderDisplay } from "@/lib/orderParser";
import type { PublicTicketView, TicketStatus } from "@/lib/types";
import { StatusBadge } from "./Badges";

interface CustomerLookupFormProps {
  initialTicketNo?: string;
  initialEmail?: string;
}

const LOOKUP_STAGES: readonly {
  status: TicketStatus;
  label: string;
  hint: string;
}[] = [
  {
    status: "待处理",
    label: "待处理",
    hint: "工单已受理，等待工作人员接入",
  },
  {
    status: "处理中",
    label: "处理中",
    hint: "工作人员正在核查问题与跟进",
  },
  {
    status: "已解决",
    label: "已解决",
    hint: "已完成核查并给出处理回复",
  },
];

function resolveStageIndex(status: TicketStatus): number {
  const index = LOOKUP_STAGES.findIndex((stage) => stage.status === status);
  return index >= 0 ? index : 0;
}

export function CustomerLookupForm({
  initialTicketNo = "",
  initialEmail = "",
}: CustomerLookupFormProps) {
  const [ticketNo, setTicketNo] = useState(initialTicketNo);
  const [email, setEmail] = useState(initialEmail);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ticket, setTicket] = useState<PublicTicketView | null>(null);

  useEffect(() => {
    if (initialTicketNo) {
      setTicketNo(initialTicketNo);
    }
    if (initialEmail) {
      setEmail(initialEmail);
    }
  }, [initialTicketNo, initialEmail]);

  async function runLookup(targetTicketNo: string, targetEmail: string) {
    if (!targetTicketNo.trim() || !targetEmail.trim()) {
      setError("请同时输入工单编号与提交时使用的联系邮箱。");
      return;
    }

    setIsLoading(true);
    setError(null);
    try {
      const result = await lookupPublicTicket(targetTicketNo, targetEmail);
      setTicket(result);
    } catch (err) {
      setTicket(null);
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("查询失败，请稍后重试。");
      }
    } finally {
      setIsLoading(false);
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await runLookup(ticketNo, email);
  }

  return (
    <div className="space-y-6">
      <form onSubmit={handleSubmit} className="editorial-card p-6 sm:p-8" noValidate>
        <div className="border-b border-hairline pb-5">
          <h2 className="text-lg font-semibold text-ink-primary">查询工单进度</h2>
          <p className="mt-1 text-sm text-ink-secondary">
            请输入工单编号与提交时填写的联系邮箱，随时查看处理进展与官方回复。
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="mt-5 flex items-start gap-2.5 rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-sm text-[#9B3B33]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2">
          <div>
            <label
              htmlFor="lookup_ticket_no"
              className="mb-1.5 block text-sm font-medium text-ink-primary"
            >
              工单编号 <span className="text-[#9B3B33]">*</span>
            </label>
            <input
              id="lookup_ticket_no"
              type="text"
              value={ticketNo}
              onChange={(e) => setTicketNo(e.target.value)}
              placeholder="例如：TKT-20261126-0001"
              className="editorial-input font-mono tabular-nums"
            />
          </div>

          <div>
            <label
              htmlFor="lookup_email"
              className="mb-1.5 block text-sm font-medium text-ink-primary"
            >
              提交邮箱 <span className="text-[#9B3B33]">*</span>
            </label>
            <input
              id="lookup_email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@example.com"
              className="editorial-input"
            />
          </div>
        </div>

        <div className="mt-6 flex justify-end border-t border-hairline pt-5">
          <button
            type="submit"
            disabled={isLoading}
            className="btn-primary min-w-[130px]"
          >
            {isLoading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>查询中…</span>
              </>
            ) : (
              <>
                <Search className="h-4 w-4" />
                <span>查询进度</span>
              </>
            )}
          </button>
        </div>
      </form>

      {ticket && (
        <section
          aria-label="工单详情"
          className="editorial-card p-6 sm:p-8"
        >
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-hairline pb-5">
            <div>
              <span className="text-xs font-medium uppercase tracking-wider text-ink-muted">
                工单编号
              </span>
              <h3 className="mt-1 font-mono text-xl font-semibold text-ink-primary tabular-nums">
                {ticket.ticket_no}
              </h3>
            </div>
            <StatusBadge status={ticket.status} />
          </div>

          <dl className="mt-5 grid grid-cols-1 gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-hairline/70 bg-porcelain px-4 py-3">
              <dt className="text-xs text-ink-muted">客户姓名</dt>
              <dd className="mt-1 font-medium text-ink-primary">
                {ticket.customer_name}
              </dd>
            </div>
            <div className="rounded-lg border border-hairline/70 bg-porcelain px-4 py-3">
              <dt className="text-xs text-ink-muted">关联订单号</dt>
              <dd className="mt-1 font-mono text-ink-primary tabular-nums">
                {formatPublicOrderDisplay(ticket.order_id, ticket.description)}
              </dd>
            </div>
            <div className="rounded-lg border border-hairline/70 bg-porcelain px-4 py-3">
              <dt className="text-xs text-ink-muted">创建时间</dt>
              <dd className="mt-1 text-ink-primary tabular-nums">
                {formatDateTime(ticket.created_at)}
              </dd>
            </div>
            <div className="rounded-lg border border-hairline/70 bg-porcelain px-4 py-3">
              <dt className="text-xs text-ink-muted">最近更新</dt>
              <dd className="mt-1 text-ink-primary tabular-nums">
                {formatDateTime(ticket.updated_at)}
              </dd>
            </div>
          </dl>

          <div className="mt-5">
            <h4 className="text-xs font-medium uppercase tracking-wider text-ink-muted">
              问题描述
            </h4>
            <p className="mt-2 whitespace-pre-wrap rounded-xl border border-hairline bg-porcelain p-4 text-sm leading-relaxed text-ink-primary">
              {ticket.description}
            </p>
          </div>

          {(() => {
            const activeStageIndex = resolveStageIndex(ticket.status);
            const isResolved = ticket.status === "已解决";
            return (
              <div
                aria-label="工单处理进度"
                className="mt-6 rounded-xl border border-hairline bg-porcelain p-4 sm:p-5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-xs font-medium uppercase tracking-wider text-ink-muted">
                    处理进度
                  </h4>
                  <span className="text-xs font-medium text-celadon">
                    当前阶段：{LOOKUP_STAGES[activeStageIndex].label}
                  </span>
                </div>

                <ol className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-4">
                  {LOOKUP_STAGES.map((stage, index) => {
                    const isCompleted =
                      index < activeStageIndex ||
                      (isResolved && index === activeStageIndex);
                    const isCurrent = index === activeStageIndex;

                    return (
                      <li
                        key={stage.status}
                        aria-current={isCurrent ? "step" : undefined}
                        className={`relative rounded-lg border px-3.5 py-3 transition-colors ${
                          isCurrent
                            ? "border-celadon bg-white shadow-card"
                            : isCompleted
                              ? "border-celadon-ring bg-celadon-wash/50"
                              : "border-hairline/80 bg-white/60"
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          <span
                            className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                              isCompleted
                                ? "bg-celadon text-white"
                                : isCurrent
                                  ? "border-2 border-celadon bg-celadon-wash text-celadon"
                                  : "border border-hairline bg-stonewash text-ink-muted"
                            }`}
                          >
                            {isCompleted ? (
                              <Check className="h-3.5 w-3.5" strokeWidth={2.2} />
                            ) : (
                              <span>{index + 1}</span>
                            )}
                          </span>
                          <div className="flex min-w-0 items-center gap-2">
                            <span
                              className={`text-sm font-medium ${
                                isCurrent || isCompleted
                                  ? "text-ink-primary"
                                  : "text-ink-muted"
                              }`}
                            >
                              {stage.label}
                            </span>
                            {isCurrent && (
                              <span className="rounded-full bg-celadon-wash px-2 py-0.5 text-[11px] font-medium text-celadon">
                                {isResolved ? "已完成" : "进行中"}
                              </span>
                            )}
                          </div>
                        </div>
                        <p
                          className={`mt-1.5 pl-8 text-xs leading-relaxed ${
                            isCurrent || isCompleted
                              ? "text-ink-secondary"
                              : "text-ink-muted"
                          }`}
                        >
                          {stage.hint}
                        </p>
                      </li>
                    );
                  })}
                </ol>
              </div>
            );
          })()}

          <div className="mt-6">
            <h4 className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-ink-muted">
              <MessageSquare className="h-3.5 w-3.5 text-celadon" />
              <span>官方处理回复</span>
            </h4>
            {ticket.public_reply ? (
              <div className="mt-2 rounded-xl border border-celadon-ring bg-celadon-wash/60 p-5 text-sm leading-relaxed text-ink-primary">
                <p className="whitespace-pre-wrap">{ticket.public_reply}</p>
              </div>
            ) : (
              <div className="mt-2 flex items-center gap-2 rounded-xl border border-dashed border-hairline bg-stonewash/50 px-4 py-4 text-sm text-ink-secondary">
                <Clock className="h-4 w-4 text-ink-muted" />
                <span>工作人员正在处理您的工单，暂无公开回复，请稍后刷新查看。</span>
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
