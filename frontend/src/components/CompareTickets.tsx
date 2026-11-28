"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  BellRing,
  GitCompareArrows,
  Inbox,
  Loader2,
  RefreshCw,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import { AiTriagePipeline } from "@/components/AiTriagePipeline";
import {
  AnalysisBadge,
  NotificationBadge,
  PriorityBadge,
} from "@/components/Badges";
import {
  AmbiguousTransportError,
  createPublicTicket,
  fetchAdminTicketDetail,
  generateSubmissionId,
} from "@/lib/api";
import { getDemoQuickFillPreset } from "@/lib/demoPresets";
import { formatDateTime } from "@/lib/format";
import { extractOrderCandidates } from "@/lib/orderParser";
import type {
  AdminTicketDetail,
  CreateTicketPayload,
  PublicTicketView,
} from "@/lib/types";
import { replaceOrder, type ReceiverMessage } from "@/lib/walkthrough";

type ReceiverState =
  | { status: "loading" }
  | { status: "available"; count: number; messages: ReceiverMessage[] }
  | { status: "unavailable" };

interface ComparisonSide {
  payload: CreateTicketPayload;
  receipt?: PublicTicketView;
  detail?: AdminTicketDetail;
  receiver?: ReceiverState;
  isLoading: boolean;
  error?: string;
}

function ReceiverSummaryCard({
  receiver,
  onRefresh,
}: {
  receiver?: ReceiverState;
  onRefresh: () => void;
}) {
  const isLoading = !receiver || receiver.status === "loading";

  return (
    <section
      aria-label="模拟飞书接收端回执"
      className="editorial-card space-y-3 p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
        <div className="flex items-center gap-1.5">
          <BellRing className="h-4 w-4 text-celadon" aria-hidden="true" />
          <h3 className="text-sm font-semibold text-ink-primary">
            模拟飞书接收端回执
          </h3>
        </div>

        <div className="flex items-center gap-2">
          {receiver?.status === "available" && (
            <span
              className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums ${
                receiver.count > 0
                  ? "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]"
                  : "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]"
              }`}
            >
              匹配 {receiver.count} 条
            </span>
          )}
          <button
            type="button"
            onClick={onRefresh}
            disabled={isLoading}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-white px-2 py-1 text-xs font-medium text-ink-secondary transition-colors hover:bg-stonewash hover:text-ink-primary disabled:cursor-not-allowed disabled:opacity-55"
          >
            <RefreshCw
              className={`h-3 w-3 ${isLoading ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>刷新</span>
          </button>
        </div>
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-xs text-ink-secondary">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-celadon" aria-hidden="true" />
          <span>正在读取模拟接收端告警记录…</span>
        </div>
      )}

      {receiver?.status === "unavailable" && (
        <p
          role="status"
          className="rounded-lg border border-[#EADAB7] bg-[#FAF4E6] px-3 py-2 text-xs leading-relaxed text-[#8B641E]"
        >
          模拟接收端暂不可用（不影响工单与 AI 流水线状态），可稍后点击刷新重试。
        </p>
      )}

      {receiver?.status === "available" && receiver.count === 0 && (
        <div className="flex items-center gap-2 rounded-lg border border-hairline bg-porcelain/70 px-3 py-2.5 text-xs text-ink-secondary">
          <Inbox className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
          <span>未收到匹配的紧急告警（仅高优先级工单会触发告警投递）。</span>
        </div>
      )}

      {receiver?.status === "available" && receiver.count > 0 && (
        <div className="space-y-2">
          <p className="text-xs text-ink-secondary">
            本次运行已匹配 {receiver.count} 条告警（服务重启后收件箱会清空）：
          </p>
          <ul className="space-y-2">
            {receiver.messages.map((message) => (
              <li
                key={message.id}
                className="rounded-lg border border-hairline bg-porcelain/70 p-3"
              >
                <div className="mb-1.5 flex items-center justify-between text-[11px] text-ink-muted">
                  <span className="font-mono">告警 #{message.id}</span>
                  <span className="font-mono tabular-nums">
                    {formatDateTime(message.received_at)}
                  </span>
                </div>
                <pre className="max-h-36 overflow-y-auto whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-ink-primary">
                  {message.text}
                </pre>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function ComparisonSideCard({
  index,
  side,
  busy,
  onRetry,
  onRefreshReceiver,
}: {
  index: number;
  side: ComparisonSide;
  busy: boolean;
  onRetry: (index: number) => void;
  onRefreshReceiver: (index: number) => void;
}) {
  const receiverCount =
    side.receiver?.status === "available" ? side.receiver.count : null;

  return (
    <div className="space-y-4">
      <div className="editorial-card space-y-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md border border-hairline bg-stonewash px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
                对比组 {index + 1}
              </span>
              <h2 className="text-base font-semibold text-ink-primary">
                订单{" "}
                <span className="font-mono">{side.payload.order_id}</span>
              </h2>
            </div>

            {side.receipt && (
              <Link
                href={`/admin/tickets/${encodeURIComponent(side.receipt.ticket_no)}`}
                className="inline-flex items-center gap-1 font-mono text-xs font-medium text-celadon hover:text-celadon-hover hover:underline"
              >
                <span>{side.receipt.ticket_no}</span>
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            )}
          </div>

          {side.isLoading ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#D4DFEC] bg-[#EEF2F7] px-2.5 py-0.5 text-xs font-medium text-[#4A6282]">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
              <span>创建并分析中…</span>
            </span>
          ) : (
            side.detail && (
              <div className="flex flex-wrap items-center gap-1.5">
                <PriorityBadge priority={side.detail.ai_priority} />
                <AnalysisBadge status={side.detail.analysis_status} />
                <NotificationBadge status={side.detail.notification_status} />
              </div>
            )
          )}
        </div>

        {side.error && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#EED0CB] bg-[#FBF0EE] px-3.5 py-2.5 text-xs text-[#9B3B33]"
          >
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="leading-relaxed">{side.error}</span>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => onRetry(index)}
              className="btn-secondary shrink-0 px-3 py-1.5 text-xs"
            >
              重试此侧
            </button>
          </div>
        )}
      </div>

      {side.detail && (
        <>
          <AiTriagePipeline
            detail={side.detail}
            variant="compact"
            receiverCount={receiverCount}
          />

          <ReceiverSummaryCard
            receiver={side.receiver}
            onRefresh={() => onRefreshReceiver(index)}
          />

          <section
            aria-label="AI 处理建议摘要"
            className="editorial-card space-y-2 p-4"
          >
            <div className="flex items-center gap-1.5 border-b border-hairline pb-2">
              <Sparkles className="h-4 w-4 text-celadon" aria-hidden="true" />
              <h3 className="text-sm font-semibold text-ink-primary">
                AI 处理建议摘要
              </h3>
            </div>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-secondary">
              {side.detail.ai_suggestion?.trim() || "暂无 AI 处理建议。"}
            </p>
          </section>
        </>
      )}
    </div>
  );
}

const PAYMENT_DEMO_PRESET = getDemoQuickFillPreset("duplicate_charge_a1002");

/**
 * Side-by-side order comparison workbench using real public submissions and 5-step AI pipelines.
 */
export function CompareTickets() {
  const [description, setDescription] = useState(PAYMENT_DEMO_PRESET.description);
  const [name, setName] = useState(PAYMENT_DEMO_PRESET.customerName);
  const [email, setEmail] = useState(PAYMENT_DEMO_PRESET.customerEmail);
  const [firstOrder, setFirstOrder] = useState("A1002");
  const [secondOrder, setSecondOrder] = useState("A1001");
  const [sides, setSides] = useState<ComparisonSide[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const runGenerationRef = useRef(0);

  const secondDescription = replaceOrder(description, firstOrder, secondOrder);
  const inputsLocked = busy || sides.length > 0;

  async function loadSideReceiver(
    index: number,
    ticketNo: string,
    generation: number,
  ): Promise<void> {
    setSides((previous) =>
      previous.map((item, idx) =>
        idx === index ? { ...item, receiver: { status: "loading" } } : item,
      ),
    );

    let nextReceiver: ReceiverState;
    try {
      const response = await fetch(
        `/receiver/${encodeURIComponent(ticketNo)}`,
        { cache: "no-store" },
      );
      if (!response.ok) {
        nextReceiver = { status: "unavailable" };
      } else {
        const data = (await response.json()) as {
          status?: string;
          count?: number;
          messages?: ReceiverMessage[];
        };
        if (data.status === "available" && Array.isArray(data.messages)) {
          nextReceiver = {
            status: "available",
            count:
              typeof data.count === "number"
                ? data.count
                : data.messages.length,
            messages: data.messages,
          };
        } else {
          nextReceiver = { status: "unavailable" };
        }
      }
    } catch {
      // EXIT: Receiver unavailability is isolated and never fails the ticket comparison side.
      nextReceiver = { status: "unavailable" };
    }

    if (runGenerationRef.current !== generation) {
      return;
    }

    setSides((previous) =>
      previous.map((item, idx) =>
        idx === index ? { ...item, receiver: nextReceiver } : item,
      ),
    );
  }

  async function updateSide(
    index: number,
    side: ComparisonSide,
    generation: number,
  ): Promise<void> {
    let next: ComparisonSide = { ...side, isLoading: true, error: undefined };
    setSides((previous) =>
      previous.map((item, idx) => (idx === index ? next : item)),
    );

    try {
      if (!next.receipt) {
        const result = await createPublicTicket(next.payload);
        if (runGenerationRef.current !== generation) {
          return;
        }
        next = { ...next, receipt: result.ticket };
        const issued = next;
        setSides((previous) =>
          previous.map((item, idx) => (idx === index ? issued : item)),
        );
      }

      const detail = await fetchAdminTicketDetail(next.receipt!.ticket_no);
      if (runGenerationRef.current !== generation) {
        return;
      }

      next = {
        ...next,
        detail,
        isLoading: false,
        receiver: { status: "loading" },
      };
      setSides((previous) =>
        previous.map((item, idx) => (idx === index ? next : item)),
      );

      void loadSideReceiver(index, detail.ticket_no, generation);
    } catch (failure) {
      if (runGenerationRef.current !== generation) {
        return;
      }
      // EXIT: Retrying keeps the original submission key or fetches the issued receipt.
      next = {
        ...next,
        isLoading: false,
        error:
          failure instanceof AmbiguousTransportError
            ? failure.message
            : "操作未完成，请重试此侧。",
      };
      setSides((previous) =>
        previous.map((item, idx) => (idx === index ? next : item)),
      );
    }
  }

  async function start() {
    if (busy || sides.length > 0) return;

    const trimmedName = name.trim();
    const trimmedEmail = email.trim();
    const trimmedFirstOrder = firstOrder.trim();
    const trimmedSecondOrder = secondOrder.trim();
    const trimmedDescription = description.trim();

    if (
      !trimmedName ||
      !trimmedEmail ||
      !trimmedFirstOrder ||
      !trimmedSecondOrder ||
      !trimmedDescription
    ) {
      setError("请完整填写客户信息、两个对比订单号及投诉内容。");
      return;
    }

    const nextSecondDescription = replaceOrder(
      trimmedDescription,
      trimmedFirstOrder,
      trimmedSecondOrder,
    );

    if (
      extractOrderCandidates(trimmedFirstOrder, trimmedDescription).length >
        1 ||
      extractOrderCandidates(trimmedSecondOrder, nextSecondDescription).length >
        1
    ) {
      setError("描述中包含多个不同订单号，请先编辑为每次仅核查一个订单。");
      return;
    }

    setError("");
    setBusy(true);
    const generation = runGenerationRef.current + 1;
    runGenerationRef.current = generation;

    const common = { customer_name: trimmedName, customer_email: trimmedEmail };
    const created: ComparisonSide[] = [
      {
        payload: {
          ...common,
          submission_id: generateSubmissionId(),
          order_id: trimmedFirstOrder,
          description: trimmedDescription,
        },
        isLoading: true,
      },
      {
        payload: {
          ...common,
          submission_id: generateSubmissionId(),
          order_id: trimmedSecondOrder,
          description: nextSecondDescription,
        },
        isLoading: false,
      },
    ];

    setSides(created);
    await updateSide(0, created[0], generation);
    if (runGenerationRef.current === generation) {
      await updateSide(1, created[1], generation);
    }
    if (runGenerationRef.current === generation) {
      setBusy(false);
    }
  }

  async function retry(index: number) {
    const target = sides[index];
    if (busy || !target) return;

    setBusy(true);
    const generation = runGenerationRef.current;
    await updateSide(index, target, generation);
    if (runGenerationRef.current === generation) {
      setBusy(false);
    }
  }

  function handleReset() {
    if (busy) return;
    runGenerationRef.current += 1;
    setSides([]);
    setError("");
  }

  function handleRefreshReceiver(index: number) {
    const ticketNo = sides[index]?.detail?.ticket_no;
    if (!ticketNo) return;
    void loadSideReceiver(index, ticketNo, runGenerationRef.current);
  }

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Link
          href="/admin"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-secondary hover:text-celadon"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          <span>返回工单管理列表</span>
        </Link>

        <div className="flex items-center gap-2.5">
          <GitCompareArrows className="h-5 w-5 text-celadon" aria-hidden="true" />
          <h1 className="text-2xl font-semibold tracking-tight text-ink-primary">
            对比两张订单
          </h1>
        </div>

        <p className="max-w-3xl text-sm leading-relaxed text-ink-secondary">
          此操作将创建两张真实工单并各自执行完整 AI 研判流程，用于并排观察订单核查事实、优先级定级、部门分流、处理建议与紧急告警触发的差异。
        </p>
      </div>

      <section
        aria-label="对比工单配置"
        className="editorial-card space-y-4 p-6"
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <label className="block space-y-1.5 text-xs font-medium text-ink-secondary">
            <span>客户姓名</span>
            <input
              type="text"
              className="editorial-input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={inputsLocked}
            />
          </label>

          <label className="block space-y-1.5 text-xs font-medium text-ink-secondary">
            <span>联系邮箱</span>
            <input
              type="email"
              className="editorial-input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={inputsLocked}
            />
          </label>

          <label className="block space-y-1.5 text-xs font-medium text-ink-secondary">
            <span>第一张订单</span>
            <input
              type="text"
              className="editorial-input font-mono"
              value={firstOrder}
              onChange={(e) => setFirstOrder(e.target.value)}
              disabled={inputsLocked}
            />
          </label>

          <label className="block space-y-1.5 text-xs font-medium text-ink-secondary">
            <span>第二张订单</span>
            <input
              type="text"
              className="editorial-input font-mono"
              value={secondOrder}
              onChange={(e) => setSecondOrder(e.target.value)}
              disabled={inputsLocked}
            />
          </label>
        </div>

        <label className="block space-y-1.5 text-xs font-medium text-ink-secondary">
          <span>投诉内容（将作为第一张订单的提交正文）</span>
          <textarea
            rows={3}
            className="editorial-input resize-y leading-relaxed"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            disabled={inputsLocked}
          />
        </label>

        <div className="rounded-lg border border-hairline bg-porcelain/75 px-3.5 py-2.5 text-xs leading-relaxed text-ink-secondary">
          <span className="font-medium text-ink-primary">第二次提交内容预览：</span>
          <span>{secondDescription}</span>
        </div>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-[#EED0CB] bg-[#FBF0EE] px-3.5 py-2.5 text-xs text-[#9B3B33]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            className="btn-primary"
            disabled={busy || sides.length > 0}
            onClick={start}
          >
            {busy ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                <span>正在创建并对比…</span>
              </>
            ) : (
              <>
                <GitCompareArrows className="h-4 w-4" aria-hidden="true" />
                <span>创建并对比</span>
              </>
            )}
          </button>

          {sides.length > 0 && (
            <button
              type="button"
              className="btn-secondary"
              disabled={busy}
              onClick={handleReset}
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              <span>重新对比</span>
            </button>
          )}
        </div>
      </section>

      {sides.length > 0 && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          {sides.map((side, index) => (
            <ComparisonSideCard
              key={side.payload.submission_id}
              index={index}
              side={side}
              busy={busy}
              onRetry={retry}
              onRefreshReceiver={handleRefreshReceiver}
            />
          ))}
        </div>
      )}
    </div>
  );
}
