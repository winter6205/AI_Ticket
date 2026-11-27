/**
 * Pure 5-step AI triage pipeline state-mapping model derived from AdminTicketDetail.
 * Attributes verified order/payment facts strictly to the last applied effective run.
 */
import { formatLatency, formatNumber, formatOrderSource } from "./format.ts";
import { effectiveRun as selectEffectiveRun } from "./walkthrough.ts";
import type {
  AdminTicketDetail,
  AnalysisRun,
  NotificationAttempt,
  ToolCall,
} from "./types.ts";

export type PipelineStageKey =
  | "order_resolution"
  | "tool_verification"
  | "fact_validation"
  | "routing_decision"
  | "alert_dispatch";

export type PipelineStageStatus =
  | "completed"
  | "warning"
  | "failed"
  | "skipped"
  | "running";

export interface PaymentFactSummary {
  id: string;
  amountFormatted: string;
  currency: string;
  status: string;
  paidAt: string | null;
}

export interface OrderFactSummary {
  orderId: string | null;
  orderStatus: string | null;
  exists: boolean | null;
  deniedReason: string | null;
  successfulPaymentCount: number | null;
  totalSuccessAmountFormatted: string | null;
  currency: string;
  payments: PaymentFactSummary[];
}

export interface LiveToolCallSummary {
  seqNo: number;
  toolName: string;
  orderId: string | null;
  status: "ok" | "not_found" | "denied";
  latencyMs: number;
  summary: string;
}

export interface PipelineStage {
  key: PipelineStageKey;
  stepNo: 1 | 2 | 3 | 4 | 5;
  title: string;
  status: PipelineStageStatus;
  statusLabel: string;
  summary: string;
  facts: string[];
  latencyMs: number | null;
  liveToolCalls?: LiveToolCallSummary[];
}

export interface TriagePipelineModel {
  stages: PipelineStage[];
  effectiveRun: AnalysisRun | null;
  latestRun: AnalysisRun | null;
  isRetainedFallback: boolean;
  overallStatus: PipelineStageStatus;
  orderFacts: OrderFactSummary | null;
}

export interface BuildTriagePipelineOptions {
  isRunning?: boolean;
  receiverCount?: number | null;
}

export function asNonEmptyString(value: unknown): string | null {
  if (typeof value !== "string") {
    return null;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function asFiniteNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return null;
  }
  return value;
}

function formatCentsWithCurrency(cents: unknown, currency: string): string {
  const numeric = asFiniteNumber(cents);
  if (numeric === null) {
    return "金额未知";
  }
  return `${(numeric / 100).toFixed(2)} ${currency}`;
}

export function selectLatestRun(detail: AdminTicketDetail): AnalysisRun | null {
  if (detail.analysis_runs.length === 0) {
    return null;
  }
  if (detail.latest_run_id !== null) {
    const matched = detail.analysis_runs.find(
      (run) => run.id === detail.latest_run_id,
    );
    if (matched) {
      return matched;
    }
  }
  return [...detail.analysis_runs].sort(
    (left, right) => right.run_no - left.run_no || right.id - left.id,
  )[0];
}

function findRelevantToolCall(
  calls: ToolCall[],
  toolName: string,
  effectiveOrderId: string | null,
): ToolCall | null {
  const ordered = [...calls].sort((a, b) => a.seq_no - b.seq_no || a.id - b.id);
  const matchingName = ordered.filter((call) => call.tool_name === toolName);
  if (matchingName.length === 0) {
    return null;
  }
  if (effectiveOrderId) {
    const normalizedTarget = effectiveOrderId.trim().toUpperCase();
    for (let i = matchingName.length - 1; i >= 0; i -= 1) {
      const argOrderId = asNonEmptyString(matchingName[i].arguments?.order_id);
      if (argOrderId && argOrderId.toUpperCase() === normalizedTarget) {
        return matchingName[i];
      }
    }
  }
  return matchingName[matchingName.length - 1];
}

export function extractOrderFacts(
  detail: AdminTicketDetail,
  run: AnalysisRun,
): OrderFactSummary | null {
  const orderCall = findRelevantToolCall(
    run.tool_calls,
    "query_order",
    detail.effective_order_id,
  );
  const paymentCall = findRelevantToolCall(
    run.tool_calls,
    "query_payment",
    detail.effective_order_id,
  );

  if (!orderCall && !paymentCall) {
    return null;
  }

  const orderResult = orderCall?.result ?? null;
  const paymentResult = paymentCall?.result ?? null;

  const orderDenied = orderResult?.denied === true;
  const paymentDenied = paymentResult?.denied === true;
  const deniedReason =
    orderDenied || paymentDenied
      ? (asNonEmptyString(orderResult?.reason) ??
        asNonEmptyString(paymentResult?.reason) ??
        "Tool access denied")
      : null;

  const orderId =
    asNonEmptyString(detail.effective_order_id) ??
    asNonEmptyString(orderCall?.arguments?.order_id) ??
    asNonEmptyString(paymentCall?.arguments?.order_id) ??
    asNonEmptyString(orderResult?.order_id) ??
    asNonEmptyString(paymentResult?.order_id);

  let exists: boolean | null = null;
  if (typeof orderResult?.exists === "boolean") {
    exists = orderResult.exists;
  } else if (typeof paymentResult?.exists === "boolean") {
    exists = paymentResult.exists;
  }

  const orderStatus = asNonEmptyString(orderResult?.status);
  const currency = asNonEmptyString(paymentResult?.currency) ?? "CNY";

  const rawRecords = Array.isArray(paymentResult?.records)
    ? paymentResult.records
    : [];
  const payments: PaymentFactSummary[] = rawRecords.map((entry, index) => {
    const record =
      entry && typeof entry === "object"
        ? (entry as Record<string, unknown>)
        : {};
    const recordCurrency = asNonEmptyString(record.currency) ?? currency;
    const rawId = record.id;
    const id =
      typeof rawId === "number" || typeof rawId === "string"
        ? String(rawId)
        : String(index + 1);
    return {
      id,
      amountFormatted: formatCentsWithCurrency(
        record.amount_cents,
        recordCurrency,
      ),
      currency: recordCurrency,
      status: asNonEmptyString(record.status) ?? "UNKNOWN",
      paidAt: asNonEmptyString(record.paid_at),
    };
  });

  const explicitSuccessCount = asFiniteNumber(
    paymentResult?.successful_payment_count,
  );
  const successfulPaymentCount =
    explicitSuccessCount !== null
      ? explicitSuccessCount
      : paymentCall && !paymentDenied
        ? payments.filter((item) => item.status === "SUCCESS").length
        : null;

  const totalSuccessCents = asFiniteNumber(
    paymentResult?.total_success_amount_cents,
  );
  const totalSuccessAmountFormatted =
    totalSuccessCents !== null
      ? formatCentsWithCurrency(totalSuccessCents, currency)
      : null;

  return {
    orderId,
    orderStatus,
    exists,
    deniedReason,
    successfulPaymentCount,
    totalSuccessAmountFormatted,
    currency,
    payments,
  };
}

function sumToolLatencyMs(run: AnalysisRun | null): number | null {
  if (!run || run.tool_calls.length === 0) {
    return null;
  }
  let hasNumeric = false;
  let total = 0;
  for (const call of run.tool_calls) {
    if (typeof call.latency_ms === "number" && Number.isFinite(call.latency_ms)) {
      total += call.latency_ms;
      hasNumeric = true;
    }
  }
  return hasNumeric ? total : null;
}

export function buildOrderResolutionStage(detail: {
  submitted_order_id: string | null;
  effective_order_id: string | null;
  order_source: AdminTicketDetail["order_source"] | string;
  order_candidates: string[];
}): PipelineStage {
  const candidates = detail.order_candidates ?? [];
  const isAmbiguous =
    detail.order_source === "AMBIGUOUS" ||
    (!detail.effective_order_id && candidates.length > 1);

  if (isAmbiguous) {
    const candidateList = candidates.join(" / ");
    return {
      key: "order_resolution",
      stepNo: 1,
      title: "单号解析",
      status: "warning",
      statusLabel: "多单号冲突",
      summary: candidateList
        ? `检测到多个候选订单号（${candidateList}），未自动选定唯一单号，需人工确认。`
        : "检测到多个冲突订单号，未自动选定唯一单号。",
      facts: [
        `来源：${formatOrderSource(detail.order_source)}`,
        ...(candidateList ? [`候选单号：${candidateList}`] : []),
        "生效单号：未确定",
      ],
      latencyMs: null,
    };
  }

  if (detail.effective_order_id) {
    const facts = [
      `生效单号：${detail.effective_order_id}`,
      `来源：${formatOrderSource(detail.order_source)}`,
    ];
    if (
      detail.submitted_order_id &&
      detail.submitted_order_id !== detail.effective_order_id
    ) {
      facts.push(`提交单号：${detail.submitted_order_id}`);
    }
    if (candidates.length > 1) {
      facts.push(`候选单号：${candidates.join(" / ")}`);
    }
    return {
      key: "order_resolution",
      stepNo: 1,
      title: "单号解析",
      status: "completed",
      statusLabel: "已解析",
      summary: `已锁定有效订单号 ${detail.effective_order_id}（${formatOrderSource(detail.order_source)}）。`,
      facts,
      latencyMs: null,
    };
  }

  return {
    key: "order_resolution",
    stepNo: 1,
    title: "单号解析",
    status: "skipped",
    statusLabel: "无订单号",
    summary: "工单未提供或识别到有效订单号，跳过订单绑定。",
    facts: [`来源：${formatOrderSource(detail.order_source)}`],
    latencyMs: null,
  };
}

function buildToolVerificationStage(
  detail: AdminTicketDetail,
  effectiveRun: AnalysisRun | null,
  latestRun: AnalysisRun | null,
  orderFacts: OrderFactSummary | null,
  isRetainedFallback: boolean,
  isRunning: boolean,
): PipelineStage {
  const latencyMs = sumToolLatencyMs(effectiveRun);

  if (isRunning) {
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "running",
      statusLabel: "查证中",
      summary: detail.effective_order_id
        ? `正在通过只读工具核查订单 ${detail.effective_order_id} 与支付流水…`
        : "正在评估并执行只读工具查证…",
      facts: effectiveRun ? [`当前沿用快照：Run #${effectiveRun.run_no}`] : [],
      latencyMs: null,
    };
  }

  if (!effectiveRun) {
    const hasFailed =
      detail.analysis_status === "FAILED" || latestRun?.status === "FAILED";
    if (hasFailed) {
      const failureNote = detail.analysis_error ?? latestRun?.error_message;
      return {
        key: "tool_verification",
        stepNo: 2,
        title: "只读工具查证",
        status: "failed",
        statusLabel: "未完成查证",
        summary: "尚无生效的 AI 分析运行，无法采信只读工具查证结果。",
        facts: failureNote ? [`失败原因：${failureNote}`] : ["生效工具事实：无"],
        latencyMs: null,
      };
    }
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "skipped",
      statusLabel: "待执行",
      summary: "等待 AI 分析执行只读订单与支付查证。",
      facts: [],
      latencyMs: null,
    };
  }

  if (orderFacts?.deniedReason) {
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "warning",
      statusLabel: "权限受限",
      summary: `只读工具查证受限：${orderFacts.deniedReason}。`,
      facts: [
        `访问拒绝：${orderFacts.deniedReason}`,
        `来源运行：Run #${effectiveRun.run_no}`,
      ],
      latencyMs,
    };
  }

  if (orderFacts?.exists === false) {
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "warning",
      statusLabel: "订单不存在",
      summary: `只读工具核查订单 ${orderFacts.orderId ?? detail.effective_order_id ?? ""} 不存在（exists: false），未发现支付流水。`,
      facts: [
        "订单核查：exists: false（订单不存在）",
        `成功付款：${orderFacts.successfulPaymentCount ?? 0} 笔`,
        ...(isRetainedFallback ? [`沿用运行：Run #${effectiveRun.run_no}`] : []),
      ],
      latencyMs,
    };
  }

  if (detail.order_source === "AMBIGUOUS" && !orderFacts) {
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "skipped",
      statusLabel: "冲突跳过",
      summary: "存在未澄清的多订单号冲突，跳过自动工具查证以避免误查。",
      facts: [`来源运行：Run #${effectiveRun.run_no}`],
      latencyMs,
    };
  }

  if (!orderFacts) {
    if (detail.effective_order_id) {
      return {
        key: "tool_verification",
        stepNo: 2,
        title: "只读工具查证",
        status: "warning",
        statusLabel: "未调用工具",
        summary: `已识别订单 ${detail.effective_order_id}，但 Run #${effectiveRun.run_no} 未记录只读工具调用。`,
        facts: [`来源运行：Run #${effectiveRun.run_no}`],
        latencyMs,
      };
    }
    return {
      key: "tool_verification",
      stepNo: 2,
      title: "只读工具查证",
      status: "skipped",
      statusLabel: "无需查证",
      summary: "无有效订单号，未调用订单或支付只读工具。",
      facts: [],
      latencyMs,
    };
  }

  const facts: string[] = [];
  if (orderFacts.orderStatus) {
    facts.push(`订单状态：${orderFacts.orderStatus}`);
  }
  if (orderFacts.successfulPaymentCount !== null) {
    const amountSuffix = orderFacts.totalSuccessAmountFormatted
      ? `（${orderFacts.totalSuccessAmountFormatted}）`
      : "";
    facts.push(`成功付款：${orderFacts.successfulPaymentCount} 笔${amountSuffix}`);
  }
  for (const payment of orderFacts.payments) {
    facts.push(`付款 #${payment.id} · ${payment.amountFormatted} · ${payment.status}`);
  }
  if (isRetainedFallback) {
    facts.push(`沿用运行：Run #${effectiveRun.run_no}`);
  }

  const countText =
    orderFacts.successfulPaymentCount !== null
      ? `成功付款 ${orderFacts.successfulPaymentCount} 笔`
      : `共 ${orderFacts.payments.length} 条支付记录`;
  const totalText = orderFacts.totalSuccessAmountFormatted
    ? `，累计 ${orderFacts.totalSuccessAmountFormatted}`
    : "";

  return {
    key: "tool_verification",
    stepNo: 2,
    title: "只读工具查证",
    status: "completed",
    statusLabel: "查证完成",
    summary: `已核查订单 ${orderFacts.orderId ?? ""}${orderFacts.orderStatus ? `（${orderFacts.orderStatus}）` : ""}，${countText}${totalText}。`,
    facts,
    latencyMs,
  };
}

function buildFactValidationStage(
  detail: AdminTicketDetail,
  effectiveRun: AnalysisRun | null,
  latestRun: AnalysisRun | null,
  orderFacts: OrderFactSummary | null,
  isRetainedFallback: boolean,
  isRunning: boolean,
): PipelineStage {
  const latencyMs = effectiveRun?.latency_ms ?? latestRun?.latency_ms ?? null;

  if (isRunning) {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "running",
      statusLabel: "校验中",
      summary: "正在校验模型结论与只读工具证据是否一致…",
      facts: effectiveRun ? [`基线快照：Run #${effectiveRun.run_no}`] : [],
      latencyMs: null,
    };
  }

  if (!effectiveRun) {
    const hasFailed =
      detail.analysis_status === "FAILED" || latestRun?.status === "FAILED";
    const failureReason = detail.analysis_error ?? latestRun?.error_message;
    if (hasFailed) {
      return {
        key: "fact_validation",
        stepNo: 3,
        title: "事实与防幻觉校验",
        status: "failed",
        statusLabel: "校验失败",
        summary: failureReason
          ? `分析执行失败且无历史生效快照，未采信任何推测事实。原因：${failureReason}`
          : "分析执行失败且无历史生效快照，未采信任何推测事实。",
        facts: [
          "生效快照：无",
          ...(failureReason ? [`失败原因：${failureReason}`] : []),
        ],
        latencyMs,
      };
    }
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "skipped",
      statusLabel: "待校验",
      summary: "等待 AI 分析完成后执行事实一致性校验。",
      facts: [],
      latencyMs: null,
    };
  }

  const runMetaFacts: string[] = [`生效运行：Run #${effectiveRun.run_no}`];
  if (effectiveRun.model_name) {
    runMetaFacts.push(`模型：${effectiveRun.model_name}`);
  }
  if (effectiveRun.total_tokens !== null) {
    runMetaFacts.push(`Token：${formatNumber(effectiveRun.total_tokens)}`);
  }
  if (effectiveRun.latency_ms !== null) {
    runMetaFacts.push(`耗时：${formatLatency(effectiveRun.latency_ms)}`);
  }

  if (isRetainedFallback) {
    const failureReason = detail.analysis_error ?? latestRun?.error_message;
    const latestRunText = latestRun ? ` Run #${latestRun.run_no}` : "";
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "warning",
      statusLabel: "失败保留旧快照",
      summary: `最新分析${latestRunText}失败，已保留并沿用 Run #${effectiveRun.run_no} 的已验证事实。${failureReason ? `失败原因：${failureReason}` : ""}`,
      facts: [
        ...runMetaFacts,
        ...(latestRun ? [`失败运行：Run #${latestRun.run_no}`] : []),
        ...(failureReason ? [`失败原因：${failureReason}`] : []),
      ],
      latencyMs,
    };
  }

  if (orderFacts?.deniedReason) {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "warning",
      statusLabel: "访问受限保守校验",
      summary: "只读工具访问被拒绝，防幻觉策略禁止编造订单或付款结论。",
      facts: [...runMetaFacts, `受限原因：${orderFacts.deniedReason}`],
      latencyMs,
    };
  }

  if (orderFacts?.exists === false) {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "warning",
      statusLabel: "查无此单·防幻觉拦截",
      summary: "已确认目标订单不存在，防幻觉校验阻断虚假退款事实并抑制高优误报。",
      facts: runMetaFacts,
      latencyMs,
    };
  }

  if (detail.order_source === "AMBIGUOUS") {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "warning",
      statusLabel: "多单号保守降级",
      summary: "多单号未澄清，防幻觉规则禁止猜测单号归属，要求优先向客户核实。",
      facts: runMetaFacts,
      latencyMs,
    };
  }

  return {
    key: "fact_validation",
    stepNo: 3,
    title: "事实与防幻觉校验",
    status: "completed",
    statusLabel: "校验通过",
    summary: `Run #${effectiveRun.run_no} 事实字段与只读工具结果完全一致。`,
    facts: runMetaFacts,
    latencyMs,
  };
}

function buildRoutingDecisionStage(
  detail: AdminTicketDetail,
  effectiveRun: AnalysisRun | null,
  latestRun: AnalysisRun | null,
  isRetainedFallback: boolean,
  isRunning: boolean,
): PipelineStage {
  if (isRunning) {
    return {
      key: "routing_decision",
      stepNo: 4,
      title: "定级与部门分流",
      status: "running",
      statusLabel: "决策中",
      summary: "正在根据校验结果判定优先级与责任部门…",
      facts: [],
      latencyMs: null,
    };
  }

  if (!effectiveRun) {
    const hasFailed =
      detail.analysis_status === "FAILED" || latestRun?.status === "FAILED";
    const facts: string[] = [];
    if (detail.department_name) {
      facts.push(`当前部门：${detail.department_name}`);
    }
    if (detail.assignee_name) {
      facts.push(`当前负责人：${detail.assignee_name}`);
    }
    if (detail.assignee_overridden) {
      facts.push("人工改派：已保留人工指定");
    }

    if (hasFailed) {
      return {
        key: "routing_decision",
        stepNo: 4,
        title: "定级与部门分流",
        status: "failed",
        statusLabel: "未能定级",
        summary: "尚无生效分析运行，无法完成 AI 自动定级与分流。",
        facts,
        latencyMs: null,
      };
    }
    return {
      key: "routing_decision",
      stepNo: 4,
      title: "定级与部门分流",
      status: "skipped",
      statusLabel: "待定级",
      summary: "等待分析完成以确定工单优先级与责任部门。",
      facts,
      latencyMs: null,
    };
  }

  const priorityText = detail.ai_priority ?? effectiveRun.priority ?? "未定级";
  const categoryText = detail.ai_category ?? effectiveRun.category ?? "未分类";
  const departmentText = detail.department_name ?? "默认队列";
  const facts = [
    `优先级：${priorityText}`,
    `问题分类：${categoryText}`,
    ...(detail.department_name ? [`责任部门：${detail.department_name}`] : []),
    ...(detail.assignee_name ? [`负责人：${detail.assignee_name}`] : []),
    ...(detail.assignee_overridden ? ["人工改派：已覆盖默认分派（重分析保留）"] : []),
    ...(isRetainedFallback ? [`定级依据：沿用 Run #${effectiveRun.run_no}`] : []),
  ];

  const hasPriority = Boolean(detail.ai_priority ?? effectiveRun.priority);
  return {
    key: "routing_decision",
    stepNo: 4,
    title: "定级与部门分流",
    status: hasPriority ? "completed" : "warning",
    statusLabel: !hasPriority
      ? "定级缺失"
      : detail.assignee_overridden
        ? "已定级 · 人工改派"
        : "已定级分流",
    summary: `定级「${priorityText}」· 分类「${categoryText}」，分流至「${departmentText}」${detail.assignee_name ? `（${detail.assignee_name}）` : ""}。`,
    facts,
    latencyMs: null,
  };
}

function selectLatestAttempt(
  attempts: NotificationAttempt[],
): NotificationAttempt | null {
  if (attempts.length === 0) {
    return null;
  }
  return [...attempts].sort((a, b) => b.id - a.id)[0];
}

function buildAlertDispatchStage(
  detail: AdminTicketDetail,
  effectiveRun: AnalysisRun | null,
  isRunning: boolean,
  receiverCount: number | null,
): PipelineStage {
  const latestAttempt = selectLatestAttempt(detail.notification_attempts);
  const latencyMs = latestAttempt?.latency_ms ?? null;
  const receiverFact =
    receiverCount !== null ? [`接收端匹配：${receiverCount} 条告警`] : [];

  if (detail.notification_status === "SENT") {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "completed",
      statusLabel: "已送达 (SENT)",
      summary: "高优紧急告警已送达通知通道，状态机进入终态锁定（不可重复触发）。",
      facts: [
        "状态：SENT（终态锁定）",
        ...receiverFact,
        ...(latestAttempt?.http_status !== null &&
        latestAttempt?.http_status !== undefined
          ? [`HTTP ${latestAttempt.http_status}`]
          : []),
        ...(detail.notification_attempts.length > 0
          ? [`投递次数：${detail.notification_attempts.length} 次`]
          : []),
      ],
      latencyMs,
    };
  }

  if (isRunning) {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "running",
      statusLabel: "待评估",
      summary: "等待本次分析定级完成后评估紧急告警触发条件。",
      facts:
        detail.notification_status !== "NONE"
          ? [`当前状态：${detail.notification_status}`, ...receiverFact]
          : receiverFact,
      latencyMs: null,
    };
  }

  if (detail.notification_status === "SENDING") {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "running",
      statusLabel: "发送中 (SENDING)",
      summary: "正在向告警通道投递高优工单通知，等待回执。",
      facts: [
        "状态：SENDING",
        ...(detail.current_notification_attempt_id !== null
          ? [`尝试 ID：#${detail.current_notification_attempt_id}`]
          : []),
        ...receiverFact,
      ],
      latencyMs,
    };
  }

  if (detail.notification_status === "UNKNOWN") {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "warning",
      statusLabel: "状态未知 (UNKNOWN)",
      summary:
        "通知回执状态未知，禁止盲目重发；请先人工核对接收端后再确认是否重试。",
      facts: [
        "状态：UNKNOWN（需人工核对）",
        ...(detail.current_notification_attempt_id !== null
          ? [`尝试 ID：#${detail.current_notification_attempt_id}`]
          : []),
        ...(detail.notification_error
          ? [`异常：${detail.notification_error}`]
          : []),
        ...receiverFact,
      ],
      latencyMs,
    };
  }

  if (detail.notification_status === "FAILED") {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "failed",
      statusLabel: "发送失败 (FAILED)",
      summary: detail.notification_error
        ? `紧急告警投递失败，可人工触发重试。原因：${detail.notification_error}`
        : "紧急告警投递失败，可人工触发重试。",
      facts: [
        "状态：FAILED（可人工重试）",
        ...(detail.notification_error
          ? [`错误：${detail.notification_error}`]
          : []),
        ...(latestAttempt?.http_status !== null &&
        latestAttempt?.http_status !== undefined
          ? [`HTTP ${latestAttempt.http_status}`]
          : []),
        ...receiverFact,
      ],
      latencyMs,
    };
  }

  if (detail.ai_priority === "高" && effectiveRun !== null) {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "warning",
      statusLabel: "未触发 (NONE)",
      summary: "当前工单为高优先级，但尚未记录到紧急告警发送状态。",
      facts: ["状态：NONE", ...receiverFact],
      latencyMs,
    };
  }

  return {
    key: "alert_dispatch",
    stepNo: 5,
    title: "紧急告警状态机",
    status: "skipped",
    statusLabel: "未触发 (NONE)",
    summary:
      effectiveRun === null
        ? "尚无生效的高优定级结论，未触发紧急告警。"
        : "当前优先级非「高」，无需触发紧急告警。",
    facts: ["触发规则：仅「高」优先级触发", ...receiverFact],
    latencyMs,
  };
}

export function resolveOverallStatus(
  stages: PipelineStage[],
  isRunning: boolean,
): PipelineStageStatus {
  if (isRunning || stages.some((stage) => stage.status === "running")) {
    return "running";
  }
  if (stages.some((stage) => stage.status === "failed")) {
    return "failed";
  }
  if (stages.some((stage) => stage.status === "warning")) {
    return "warning";
  }
  if (stages.some((stage) => stage.status === "completed")) {
    return "completed";
  }
  return "skipped";
}

/**
 * Derive the 5-step causal AI triage pipeline model from an AdminTicketDetail snapshot.
 */
export function buildTriagePipeline(
  detail: AdminTicketDetail,
  options: BuildTriagePipelineOptions = {},
): TriagePipelineModel {
  const effectiveRun = selectEffectiveRun(detail) ?? null;
  const latestRun = selectLatestRun(detail);
  const isRunning =
    Boolean(options.isRunning) || latestRun?.status === "RUNNING";
  const isRetainedFallback =
    effectiveRun !== null &&
    (detail.analysis_status === "FAILED" ||
      (latestRun !== null &&
        latestRun.id !== effectiveRun.id &&
        latestRun.status === "FAILED"));

  const orderFacts = effectiveRun
    ? extractOrderFacts(detail, effectiveRun)
    : null;
  const receiverCount =
    typeof options.receiverCount === "number" &&
    Number.isFinite(options.receiverCount)
      ? options.receiverCount
      : null;

  const stages: PipelineStage[] = [
    buildOrderResolutionStage(detail),
    buildToolVerificationStage(
      detail,
      effectiveRun,
      latestRun,
      orderFacts,
      isRetainedFallback,
      isRunning,
    ),
    buildFactValidationStage(
      detail,
      effectiveRun,
      latestRun,
      orderFacts,
      isRetainedFallback,
      isRunning,
    ),
    buildRoutingDecisionStage(
      detail,
      effectiveRun,
      latestRun,
      isRetainedFallback,
      isRunning,
    ),
    buildAlertDispatchStage(detail, effectiveRun, isRunning, receiverCount),
  ];

  return {
    stages,
    effectiveRun,
    latestRun,
    isRetainedFallback,
    overallStatus: resolveOverallStatus(stages, isRunning),
    orderFacts,
  };
}
