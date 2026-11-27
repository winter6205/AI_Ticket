/**
 * Incremental live SSE reanalysis state reducer and 5-step pipeline builder.
 */
import { formatLatency } from "./format.ts";
import type {
  NotificationEvaluatedEventData,
  OrderResolvedEventData,
  ReanalysisSseEvent,
  RoutingAppliedEventData,
  ToolCalledEventData,
  ValidationCompletedEventData,
} from "./sseStream.ts";
import {
  asNonEmptyString,
  buildOrderResolutionStage,
  buildTriagePipeline,
  extractOrderFacts,
  resolveOverallStatus,
  selectLatestRun,
  type LiveToolCallSummary,
  type PipelineStage,
  type PipelineStageStatus,
  type TriagePipelineModel,
} from "./triagePipeline.ts";
import type {
  AdminTicketDetail,
  AnalysisRun,
  NotificationStatus,
} from "./types.ts";
import { effectiveRun as selectEffectiveRun } from "./walkthrough.ts";

export interface LiveTriageState {
  baseDetail: AdminTicketDetail;
  isRunning: boolean;
  runId: number | null;
  runNo: number | null;
  orderResolution: OrderResolvedEventData | null;
  llmIteration: number | null;
  modelName: string | null;
  toolCalls: ToolCalledEventData[];
  validation: ValidationCompletedEventData | null;
  routing: RoutingAppliedEventData | null;
  notification: NotificationEvaluatedEventData | null;
  terminalStatus: "completed" | "failed" | null;
  errorMessage: string | null;
  finalDetail: AdminTicketDetail | null;
}

/**
 * Create the initial live SSE pipeline state when a reanalysis run begins.
 */
export function createInitialLiveTriageState(
  baseDetail: AdminTicketDetail,
): LiveTriageState {
  return {
    baseDetail,
    isRunning: true,
    runId: null,
    runNo: null,
    orderResolution: null,
    llmIteration: null,
    modelName: null,
    toolCalls: [],
    validation: null,
    routing: null,
    notification: null,
    terminalStatus: null,
    errorMessage: null,
    finalDetail: null,
  };
}

function upsertToolCall(
  calls: ToolCalledEventData[],
  nextCall: ToolCalledEventData,
): ToolCalledEventData[] {
  const existingIndex = calls.findIndex(
    (item) => item.seq_no === nextCall.seq_no,
  );
  if (existingIndex < 0) {
    return [...calls, nextCall];
  }
  return calls.map((item, idx) => (idx === existingIndex ? nextCall : item));
}

/**
 * Apply one incoming SSE reanalysis event to the incremental pipeline state.
 */
export function reduceLiveTriageEvent(
  state: LiveTriageState,
  event: ReanalysisSseEvent,
): LiveTriageState {
  switch (event.event) {
    case "order_resolved":
      return {
        ...state,
        runId: event.data.run_id,
        runNo: event.data.run_no,
        orderResolution: event.data,
      };
    case "llm_started":
      return {
        ...state,
        llmIteration: event.data.iteration,
        modelName: event.data.model_name,
      };
    case "tool_called":
      return {
        ...state,
        toolCalls: upsertToolCall(state.toolCalls, event.data),
      };
    case "validation_completed":
      return { ...state, validation: event.data };
    case "routing_applied":
      return { ...state, routing: event.data };
    case "notification_evaluated":
      return { ...state, notification: event.data };
    case "completed":
      return {
        ...state,
        isRunning: false,
        terminalStatus: "completed",
        finalDetail: event.data.detail,
      };
    case "failed":
      return {
        ...state,
        isRunning: false,
        terminalStatus: "failed",
        errorMessage: event.data.error_message,
        finalDetail: event.data.detail,
      };
  }
}

function toLiveToolCallSummaries(
  calls: ToolCalledEventData[],
): LiveToolCallSummary[] {
  return [...calls]
    .sort((a, b) => a.seq_no - b.seq_no)
    .map((call) => ({
      seqNo: call.seq_no,
      toolName: call.tool_name,
      orderId: asNonEmptyString(call.arguments?.order_id),
      status: call.status,
      latencyMs: call.latency_ms,
      summary: call.summary,
    }));
}

function buildLiveOrderStage(state: LiveTriageState): PipelineStage {
  if (!state.orderResolution) {
    return {
      key: "order_resolution",
      stepNo: 1,
      title: "单号解析",
      status: "running",
      statusLabel: "解析中",
      summary: "正在解析工单提交单号与正文候选单号…",
      facts: [],
      latencyMs: null,
    };
  }
  return buildOrderResolutionStage(state.orderResolution);
}

function makeToolStage(
  status: PipelineStageStatus,
  statusLabel: string,
  summary: string,
  facts: string[],
  latencyMs: number | null,
  liveToolCalls?: LiveToolCallSummary[],
): PipelineStage {
  return {
    key: "tool_verification",
    stepNo: 2,
    title: "只读工具查证",
    status,
    statusLabel,
    summary,
    facts,
    latencyMs,
    ...(liveToolCalls ? { liveToolCalls } : {}),
  };
}

function buildLiveToolMetaFacts(
  state: LiveTriageState,
  priorEffectiveRun: AnalysisRun | null,
): string[] {
  const facts: string[] = [];
  if (state.runNo !== null) {
    facts.push(`当前运行：Run #${state.runNo}`);
  } else if (priorEffectiveRun) {
    facts.push(`沿用基线：Run #${priorEffectiveRun.run_no}`);
  }
  if (state.llmIteration !== null) {
    facts.push(
      state.modelName
        ? `第 ${state.llmIteration} 轮推理 · ${state.modelName}`
        : `第 ${state.llmIteration} 轮推理`,
    );
  }
  return facts;
}

function buildRunningLiveToolStage(
  state: LiveTriageState,
  summaries: LiveToolCallSummary[],
  metaFacts: string[],
  latencyMs: number | null,
): PipelineStage {
  if (summaries.some((call) => call.status === "denied")) {
    return makeToolStage(
      "warning",
      "权限受限",
      "只读工具访问受限，模型正在根据受限策略收敛结论…",
      metaFacts,
      latencyMs,
      summaries,
    );
  }
  if (summaries.some((call) => call.status === "not_found")) {
    return makeToolStage(
      "warning",
      "订单不存在",
      "只读工具未检索到匹配订单或支付流水，模型正在整理结果…",
      metaFacts,
      latencyMs,
      summaries,
    );
  }
  const targetOrder = state.orderResolution?.effective_order_id;
  const summary =
    summaries.length > 0
      ? `已执行 ${summaries.length} 次只读工具查证，等待模型收敛结果…`
      : targetOrder
        ? `正在通过只读工具核查订单 ${targetOrder} 与支付流水…`
        : "正在评估并执行只读工具查证…";
  return makeToolStage(
    "running",
    "查证中",
    summary,
    metaFacts,
    latencyMs,
    summaries,
  );
}

function buildCompletedLiveToolStage(
  state: LiveTriageState,
  summaries: LiveToolCallSummary[],
  metaFacts: string[],
  latencyMs: number | null,
): PipelineStage {
  const deniedCall = summaries.find((c) => c.status === "denied");
  if (deniedCall) {
    return makeToolStage(
      "warning",
      "权限受限",
      deniedCall.summary || "只读工具访问受限。",
      metaFacts,
      latencyMs,
      summaries,
    );
  }
  const notFoundCall = summaries.find((c) => c.status === "not_found");
  if (notFoundCall) {
    return makeToolStage(
      "warning",
      "订单不存在",
      notFoundCall.summary || "目标订单不存在。",
      metaFacts,
      latencyMs,
      summaries,
    );
  }
  if (state.orderResolution?.status === "ambiguous" && summaries.length === 0) {
    return makeToolStage(
      "skipped",
      "冲突跳过",
      "存在未澄清的多订单号冲突，跳过自动工具查证以避免误查。",
      metaFacts,
      null,
    );
  }
  if (summaries.length === 0) {
    const hasEffective = Boolean(state.orderResolution?.effective_order_id);
    return makeToolStage(
      hasEffective ? "warning" : "skipped",
      hasEffective ? "未调用工具" : "无需查证",
      hasEffective
        ? "已识别订单号，但本次运行未触发只读工具调用。"
        : "无有效订单号，未调用订单或支付只读工具。",
      metaFacts,
      null,
    );
  }
  return makeToolStage(
    "completed",
    "查证完成",
    `已完成 ${summaries.length} 次只读工具查证，累计工具耗时 ${formatLatency(latencyMs)}。`,
    metaFacts,
    latencyMs,
    summaries,
  );
}

function buildLiveToolStage(
  state: LiveTriageState,
  priorEffectiveRun: AnalysisRun | null,
): PipelineStage {
  if (
    !state.orderResolution &&
    state.llmIteration === null &&
    state.toolCalls.length === 0
  ) {
    return makeToolStage(
      "skipped",
      "待执行",
      "等待单号解析完成后进入只读工具查证。",
      [],
      null,
    );
  }

  const summaries = toLiveToolCallSummaries(state.toolCalls);
  const latencyMs =
    summaries.length > 0
      ? summaries.reduce((sum, call) => sum + call.latencyMs, 0)
      : null;
  const metaFacts = buildLiveToolMetaFacts(state, priorEffectiveRun);

  return state.validation
    ? buildCompletedLiveToolStage(state, summaries, metaFacts, latencyMs)
    : buildRunningLiveToolStage(state, summaries, metaFacts, latencyMs);
}

function buildLiveValidationFacts(state: LiveTriageState): string[] {
  const facts: string[] = [];
  if (state.runNo !== null) {
    facts.push(`当前运行：Run #${state.runNo}`);
  }
  if (state.modelName) {
    facts.push(`模型：${state.modelName}`);
  }
  if (state.validation?.category) {
    facts.push(`分类：${state.validation.category}`);
  }
  if (state.validation?.priority) {
    facts.push(`建议优先级：${state.validation.priority}`);
  }
  return facts;
}

function resolveLiveValidationWarning(
  state: LiveTriageState,
): { statusLabel: string; summary: string } | null {
  if (state.toolCalls.some((c) => c.status === "denied")) {
    return {
      statusLabel: "访问受限保守校验",
      summary: "只读工具访问被拒绝，防幻觉策略禁止编造订单或付款结论。",
    };
  }
  if (state.toolCalls.some((c) => c.status === "not_found")) {
    return {
      statusLabel: "查无此单·防幻觉拦截",
      summary: "已确认目标订单不存在，防幻觉校验阻断虚假退款事实。",
    };
  }
  if (state.orderResolution?.status === "ambiguous") {
    return {
      statusLabel: "多单号保守降级",
      summary: "多单号未澄清，防幻觉规则禁止猜测单号归属。",
    };
  }
  return null;
}

function buildLiveValidationStage(state: LiveTriageState): PipelineStage {
  if (!state.validation) {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: state.toolCalls.length > 0 ? "running" : "skipped",
      statusLabel: state.toolCalls.length > 0 ? "等待校验" : "待校验",
      summary: "等待模型输出后执行事实与防幻觉校验。",
      facts: [],
      latencyMs: null,
    };
  }

  const facts = buildLiveValidationFacts(state);
  if (!state.validation.valid) {
    return {
      key: "fact_validation",
      stepNo: 3,
      title: "事实与防幻觉校验",
      status: "failed",
      statusLabel: "校验未通过",
      summary: state.validation.summary || "模型输出未通过事实与防幻觉校验。",
      facts: [...facts, ...state.validation.issues],
      latencyMs: null,
    };
  }

  const warning = resolveLiveValidationWarning(state);
  return {
    key: "fact_validation",
    stepNo: 3,
    title: "事实与防幻觉校验",
    status: warning ? "warning" : "completed",
    statusLabel: warning ? warning.statusLabel : "校验通过",
    summary:
      warning?.summary ??
      (state.validation.summary || "事实字段与只读工具结果一致。"),
    facts,
    latencyMs: null,
  };
}

function buildLiveRoutingStage(state: LiveTriageState): PipelineStage {
  if (state.routing) {
    const priorityText = state.routing.priority ?? "未定级";
    const categoryText = state.routing.category ?? "未分类";
    const facts = [
      `优先级：${priorityText}`,
      `问题分类：${categoryText}`,
      `责任部门：${state.routing.assigned_department}`,
      `负责人：${state.routing.assigned_owner}`,
      ...(state.routing.assignee_overridden
        ? ["人工改派：已覆盖默认分派（重分析保留）"]
        : []),
    ];
    return {
      key: "routing_decision",
      stepNo: 4,
      title: "定级与部门分流",
      status: state.routing.priority ? "completed" : "warning",
      statusLabel: !state.routing.priority
        ? "定级缺失"
        : state.routing.assignee_overridden
          ? "已定级 · 人工改派"
          : "已定级分流",
      summary: `定级「${priorityText}」· 分类「${categoryText}」，分流至「${state.routing.assigned_department}」（${state.routing.assigned_owner}）。`,
      facts,
      latencyMs: null,
    };
  }

  if (state.validation && !state.validation.valid) {
    return {
      key: "routing_decision",
      stepNo: 4,
      title: "定级与部门分流",
      status: "failed",
      statusLabel: "未能定级",
      summary: "事实校验未通过，未能应用新一轮自动定级与分流。",
      facts: [],
      latencyMs: null,
    };
  }

  return {
    key: "routing_decision",
    stepNo: 4,
    title: "定级与部门分流",
    status: state.validation?.valid ? "running" : "skipped",
    statusLabel: state.validation?.valid ? "决策中" : "待定级",
    summary: state.validation?.valid
      ? "正在根据校验结果写入优先级与责任部门…"
      : "等待校验通过后写入优先级与部门分流。",
    facts: [],
    latencyMs: null,
  };
}

const ALERT_STATUS_TEMPLATES: Record<
  NotificationStatus,
  { status: PipelineStageStatus; statusLabel: string; summary: string; leadFact: string }
> = {
  SENT: {
    status: "completed",
    statusLabel: "已送达 (SENT)",
    summary: "高优紧急告警已送达通知通道，状态机进入终态锁定。",
    leadFact: "状态：SENT（终态锁定）",
  },
  UNKNOWN: {
    status: "warning",
    statusLabel: "状态未知 (UNKNOWN)",
    summary: "通知回执状态未知，禁止盲目重发；请先人工核对接收端。",
    leadFact: "状态：UNKNOWN（需人工核对）",
  },
  FAILED: {
    status: "failed",
    statusLabel: "发送失败 (FAILED)",
    summary: "紧急告警投递失败，可人工触发重试。",
    leadFact: "状态：FAILED（可人工重试）",
  },
  SENDING: {
    status: "running",
    statusLabel: "发送中 (SENDING)",
    summary: "正在向告警通道投递高优工单通知…",
    leadFact: "状态：SENDING",
  },
  NONE: {
    status: "skipped",
    statusLabel: "未触发 (NONE)",
    summary: "当前优先级非「高」，无需触发紧急告警。",
    leadFact: "触发规则：仅「高」优先级触发",
  },
};

function buildEvaluatedAlertStage(
  n: NotificationEvaluatedEventData,
  receiverFact: string[],
): PipelineStage {
  const template = ALERT_STATUS_TEMPLATES[n.notification_status];
  const summary =
    n.notification_status === "FAILED" && n.error_message
      ? `紧急告警投递失败，可人工触发重试。原因：${n.error_message}`
      : template.summary;
  const facts = [
    template.leadFact,
    ...(n.attempt_id !== null ? [`尝试 ID：#${n.attempt_id}`] : []),
    ...(n.http_status !== null ? [`HTTP ${n.http_status}`] : []),
    ...(n.error_message ? [`异常：${n.error_message}`] : []),
    ...receiverFact,
  ];
  return {
    key: "alert_dispatch",
    stepNo: 5,
    title: "紧急告警状态机",
    status: template.status,
    statusLabel: template.statusLabel,
    summary,
    facts,
    latencyMs: n.latency_ms,
  };
}

function buildLiveAlertStage(
  state: LiveTriageState,
  receiverCount: number | null,
): PipelineStage {
  const receiverFact =
    receiverCount !== null ? [`接收端匹配：${receiverCount} 条告警`] : [];

  if (state.notification) {
    return buildEvaluatedAlertStage(state.notification, receiverFact);
  }
  if (state.baseDetail.notification_status === "SENT") {
    return {
      key: "alert_dispatch",
      stepNo: 5,
      title: "紧急告警状态机",
      status: "completed",
      statusLabel: "已送达 (SENT)",
      summary: "高优紧急告警已送达通知通道，状态机进入终态锁定（不可重复触发）。",
      facts: ["状态：SENT（终态锁定）", ...receiverFact],
      latencyMs: null,
    };
  }
  return {
    key: "alert_dispatch",
    stepNo: 5,
    title: "紧急告警状态机",
    status: state.routing ? "running" : "skipped",
    statusLabel: state.routing ? "评估告警中" : "待评估",
    summary: state.routing
      ? "正在评估高优告警触发条件并执行通知投递…"
      : "等待本次分析定级完成后评估紧急告警触发条件。",
    facts: receiverFact,
    latencyMs: null,
  };
}

/**
 * Derive a 5-step pipeline model from live SSE stream state, reconciling to final detail when terminal.
 */
export function buildLiveTriagePipeline(
  state: LiveTriageState,
  options: { receiverCount?: number | null } = {},
): TriagePipelineModel {
  const receiverCount =
    typeof options.receiverCount === "number" &&
    Number.isFinite(options.receiverCount)
      ? options.receiverCount
      : null;

  if (state.finalDetail) {
    return buildTriagePipeline(state.finalDetail, {
      isRunning: false,
      receiverCount,
    });
  }

  const priorEffectiveRun = selectEffectiveRun(state.baseDetail) ?? null;
  const latestRun = selectLatestRun(state.baseDetail);
  const stages: PipelineStage[] = [
    buildLiveOrderStage(state),
    buildLiveToolStage(state, priorEffectiveRun),
    buildLiveValidationStage(state),
    buildLiveRoutingStage(state),
    buildLiveAlertStage(state, receiverCount),
  ];

  return {
    stages,
    effectiveRun: priorEffectiveRun,
    latestRun,
    isRetainedFallback: false,
    overallStatus: resolveOverallStatus(stages, state.isRunning),
    orderFacts: priorEffectiveRun
      ? extractOrderFacts(state.baseDetail, priorEffectiveRun)
      : null,
  };
}
