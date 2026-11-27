import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildLiveTriagePipeline,
  createInitialLiveTriageState,
  reduceLiveTriageEvent,
} from "./liveTriagePipeline.ts";
import {
  buildTriagePipeline,
  type PipelineStage,
  type PipelineStageKey,
} from "./triagePipeline.ts";
import type {
  AdminTicketDetail,
  AnalysisRun,
  NotificationAttempt,
  TicketEvent,
  ToolCall,
} from "./types.ts";

function makeToolCall(overrides: Partial<ToolCall> = {}): ToolCall {
  return {
    id: 1,
    seq_no: 1,
    tool_name: "query_order",
    arguments: { order_id: "A1002" },
    result: { exists: true, order_id: "A1002", status: "PAID" },
    latency_ms: 12,
    created_at: "2026-11-27T01:00:01Z",
    ...overrides,
  };
}

function makeRun(overrides: Partial<AnalysisRun> = {}): AnalysisRun {
  return {
    id: 1,
    run_no: 1,
    trigger_type: "CREATE",
    status: "SUCCEEDED",
    model_name: "gpt-4o-mini",
    category: "支付与退款",
    priority: "高",
    summary: "已核查订单付款记录。",
    suggestion: "建议核实并处理退款。",
    error_message: null,
    prompt_tokens: 420,
    completion_tokens: 140,
    total_tokens: 560,
    estimated_cost_usd: 0.0005,
    latency_ms: 920,
    created_at: "2026-11-27T01:00:02Z",
    tool_calls: [],
    ...overrides,
  };
}

function makeDetail(
  overrides: Partial<AdminTicketDetail> = {},
): AdminTicketDetail {
  return {
    ticket_no: "TKT-20261127-0001",
    customer_name: "张敏",
    customer_email: "zhangmin@example.com",
    verified_email: null,
    email_verified_at: null,
    description: "订单重复扣款请协助核查。",
    submitted_order_id: "A1002",
    effective_order_id: "A1002",
    order_source: "FIELD",
    order_candidates: ["A1002"],
    status: "待处理",
    ai_category: "支付与退款",
    ai_priority: "高",
    ai_summary: "订单 A1002 存在 2 笔成功支付记录。",
    ai_suggestion: "请联系财务核实重复扣款并退还多余款项。",
    analysis_status: "SUCCEEDED",
    analysis_error: null,
    latest_run_id: 1,
    department_id: "after_sales",
    department_name: "售后服务部",
    assignee_name: "王静",
    assignee_overridden: false,
    notification_status: "SENT",
    notification_error: null,
    current_notification_attempt_id: 10,
    public_reply: null,
    public_reply_at: null,
    created_at: "2026-11-27T01:00:00Z",
    updated_at: "2026-11-27T01:00:05Z",
    analysis_runs: [],
    notification_attempts: [],
    ticket_events: [],
    ...overrides,
  };
}

function stageByKey(
  stages: PipelineStage[],
  key: PipelineStageKey,
): PipelineStage {
  const stage = stages.find((item) => item.key === key);
  assert.ok(stage, `Expected stage ${key} to exist`);
  return stage;
}

describe("buildTriagePipeline", () => {
  it("models A1002 verified duplicate charge with high priority, routing, and SENT alert", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A1002" },
          result: { exists: true, order_id: "A1002", status: "PAID" },
          latency_ms: 8,
        }),
        makeToolCall({
          id: 2,
          seq_no: 2,
          tool_name: "query_payment",
          arguments: { order_id: "A1002" },
          result: {
            exists: true,
            order_id: "A1002",
            records: [
              {
                id: 2,
                order_id: "A1002",
                amount_cents: 29900,
                currency: "CNY",
                status: "SUCCESS",
                paid_at: "2026-11-26T09:00:00Z",
              },
              {
                id: 3,
                order_id: "A1002",
                amount_cents: 29900,
                currency: "CNY",
                status: "SUCCESS",
                paid_at: "2026-11-26T09:01:00Z",
              },
            ],
            successful_payment_count: 2,
            total_success_amount_cents: 59800,
            currency: "CNY",
          },
          latency_ms: 14,
        }),
      ],
    });
    const attempt: NotificationAttempt = {
      id: 10,
      event_type: "HIGH_PRIORITY_ALERT",
      trigger_type: "AUTO",
      destination_id: "feishu-after-sales",
      payload_text: "【紧急工单告警】",
      status: "SENT",
      http_status: 200,
      error_message: null,
      latency_ms: 45,
      created_at: "2026-11-27T01:00:04Z",
    };
    const detail = makeDetail({
      analysis_runs: [run1],
      notification_attempts: [attempt],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail, { receiverCount: 1 });

    assert.equal(model.stages.length, 5);
    assert.deepEqual(
      model.stages.map((stage) => [stage.stepNo, stage.key, stage.title]),
      [
        [1, "order_resolution", "单号解析"],
        [2, "tool_verification", "只读工具查证"],
        [3, "fact_validation", "事实与防幻觉校验"],
        [4, "routing_decision", "定级与部门分流"],
        [5, "alert_dispatch", "紧急告警状态机"],
      ],
    );
    assert.equal(model.isRetainedFallback, false);
    assert.equal(model.effectiveRun?.id, 1);
    assert.equal(model.overallStatus, "completed");

    assert.equal(model.orderFacts?.orderId, "A1002");
    assert.equal(model.orderFacts?.orderStatus, "PAID");
    assert.equal(model.orderFacts?.exists, true);
    assert.equal(model.orderFacts?.successfulPaymentCount, 2);
    assert.equal(model.orderFacts?.totalSuccessAmountFormatted, "598.00 CNY");
    assert.equal(model.orderFacts?.payments.length, 2);
    assert.equal(model.orderFacts?.payments[0].amountFormatted, "299.00 CNY");

    const orderStage = stageByKey(model.stages, "order_resolution");
    assert.equal(orderStage.status, "completed");

    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(toolStage.status, "completed");
    assert.equal(toolStage.latencyMs, 22);
    assert.ok(
      toolStage.facts.some((fact) =>
        fact.includes("付款 #2 · 299.00 CNY · SUCCESS"),
      ),
    );
    assert.ok(
      toolStage.facts.some((fact) =>
        fact.includes("付款 #3 · 299.00 CNY · SUCCESS"),
      ),
    );

    const validationStage = stageByKey(model.stages, "fact_validation");
    assert.equal(validationStage.status, "completed");
    assert.equal(validationStage.latencyMs, 920);

    const routingStage = stageByKey(model.stages, "routing_decision");
    assert.equal(routingStage.status, "completed");
    assert.ok(routingStage.summary.includes("高"));
    assert.ok(routingStage.summary.includes("售后服务部"));

    const alertStage = stageByKey(model.stages, "alert_dispatch");
    assert.equal(alertStage.status, "completed");
    assert.equal(alertStage.latencyMs, 45);
    assert.ok(alertStage.facts.some((fact) => fact.includes("1 条")));
  });

  it("models A1001 single charge with medium priority and NONE skipped alert", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      priority: "中",
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A1001" },
          result: { exists: true, order_id: "A1001", status: "SHIPPED" },
        }),
        makeToolCall({
          id: 2,
          seq_no: 2,
          tool_name: "query_payment",
          arguments: { order_id: "A1001" },
          result: {
            exists: true,
            order_id: "A1001",
            records: [
              {
                id: 1,
                order_id: "A1001",
                amount_cents: 19900,
                currency: "CNY",
                status: "SUCCESS",
                paid_at: "2026-11-25T10:00:00Z",
              },
            ],
            successful_payment_count: 1,
            total_success_amount_cents: 19900,
            currency: "CNY",
          },
        }),
      ],
    });
    const detail = makeDetail({
      submitted_order_id: "A1001",
      effective_order_id: "A1001",
      order_candidates: ["A1001"],
      ai_priority: "中",
      notification_status: "NONE",
      current_notification_attempt_id: null,
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.overallStatus, "completed");
    assert.equal(model.orderFacts?.successfulPaymentCount, 1);
    assert.equal(model.orderFacts?.totalSuccessAmountFormatted, "199.00 CNY");
    assert.equal(
      stageByKey(model.stages, "routing_decision").status,
      "completed",
    );
    const alertStage = stageByKey(model.stages, "alert_dispatch");
    assert.equal(alertStage.status, "skipped");
    assert.ok(alertStage.statusLabel.includes("NONE"));
  });

  it("models missing order A9999 with tool_verification warning and exists: false", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      priority: "中",
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A9999" },
          result: { exists: false, order_id: "A9999", message: "订单不存在" },
        }),
        makeToolCall({
          id: 2,
          seq_no: 2,
          tool_name: "query_payment",
          arguments: { order_id: "A9999" },
          result: {
            exists: false,
            order_id: "A9999",
            records: [],
            successful_payment_count: 0,
            total_success_amount_cents: 0,
            currency: "CNY",
          },
        }),
      ],
    });
    const detail = makeDetail({
      submitted_order_id: "A9999",
      effective_order_id: "A9999",
      order_candidates: ["A9999"],
      ai_priority: "中",
      notification_status: "NONE",
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.orderFacts?.exists, false);
    assert.equal(model.orderFacts?.orderStatus, null);
    assert.equal(model.overallStatus, "warning");

    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(toolStage.status, "warning");
    assert.ok(
      toolStage.summary.includes("不存在") ||
        toolStage.facts.some((fact) => fact.includes("exists: false")),
    );
    assert.equal(
      stageByKey(model.stages, "fact_validation").status,
      "warning",
    );
  });

  it("models unresolved multi-order conflict (AMBIGUOUS) cleanly", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      priority: "中",
      tool_calls: [],
    });
    const detail = makeDetail({
      submitted_order_id: "A1001",
      effective_order_id: null,
      order_source: "AMBIGUOUS",
      order_candidates: ["A1001", "A1002"],
      ai_priority: "中",
      notification_status: "NONE",
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.orderFacts, null);
    assert.equal(model.overallStatus, "warning");

    const orderStage = stageByKey(model.stages, "order_resolution");
    assert.equal(orderStage.status, "warning");
    assert.ok(orderStage.facts.some((fact) => fact.includes("A1001")));
    assert.ok(orderStage.facts.some((fact) => fact.includes("A1002")));

    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.ok(toolStage.status === "warning" || toolStage.status === "skipped");
    assert.equal(
      stageByKey(model.stages, "fact_validation").status,
      "warning",
    );
  });

  it("retains prior effectiveRun facts and flags warning when latest reanalysis fails", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A1002" },
          result: { exists: true, order_id: "A1002", status: "PAID" },
        }),
        makeToolCall({
          id: 2,
          seq_no: 2,
          tool_name: "query_payment",
          arguments: { order_id: "A1002" },
          result: {
            exists: true,
            order_id: "A1002",
            records: [
              {
                id: 2,
                order_id: "A1002",
                amount_cents: 29900,
                currency: "CNY",
                status: "SUCCESS",
                paid_at: "2026-11-26T09:00:00Z",
              },
            ],
            successful_payment_count: 1,
            total_success_amount_cents: 29900,
            currency: "CNY",
          },
        }),
      ],
    });
    const run2 = makeRun({
      id: 2,
      run_no: 2,
      trigger_type: "REANALYZE",
      status: "FAILED",
      category: null,
      priority: null,
      summary: null,
      suggestion: null,
      error_message: "Model timeout after 15s",
      total_tokens: null,
      estimated_cost_usd: null,
      latency_ms: 15000,
      tool_calls: [],
    });
    const events: TicketEvent[] = [
      {
        id: 1,
        event_type: "ANALYSIS_SUCCEEDED",
        actor: "system",
        payload: { run_id: 1 },
        created_at: "2026-11-27T01:00:02Z",
      },
      {
        id: 2,
        event_type: "ANALYSIS_FAILED",
        actor: "operator",
        payload: { run_id: 2 },
        created_at: "2026-11-27T01:05:00Z",
      },
    ];
    const detail = makeDetail({
      analysis_status: "FAILED",
      analysis_error: "Model timeout after 15s",
      latest_run_id: 2,
      analysis_runs: [run1, run2],
      ticket_events: events,
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.isRetainedFallback, true);
    assert.equal(model.effectiveRun?.id, 1);
    assert.equal(model.latestRun?.id, 2);
    assert.equal(model.orderFacts?.orderId, "A1002");
    assert.equal(model.orderFacts?.payments[0].amountFormatted, "299.00 CNY");
    assert.equal(model.overallStatus, "warning");

    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(toolStage.status, "completed");
    assert.ok(toolStage.facts.some((fact) => fact.includes("Run #1")));

    const validationStage = stageByKey(model.stages, "fact_validation");
    assert.equal(validationStage.status, "warning");
    assert.ok(validationStage.summary.includes("Run #1"));
    assert.ok(validationStage.summary.includes("Model timeout"));
  });

  it("invents zero facts when initial analysis fails with no effective snapshot", () => {
    const failedRun = makeRun({
      id: 1,
      run_no: 1,
      status: "FAILED",
      category: null,
      priority: null,
      summary: null,
      suggestion: null,
      error_message: "LLM upstream unavailable",
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_payment",
          arguments: { order_id: "A1002" },
          result: {
            exists: true,
            order_id: "A1002",
            records: [
              {
                id: 99,
                order_id: "A1002",
                amount_cents: 29900,
                currency: "CNY",
                status: "SUCCESS",
                paid_at: null,
              },
            ],
            successful_payment_count: 1,
            total_success_amount_cents: 29900,
            currency: "CNY",
          },
        }),
      ],
    });
    const detail = makeDetail({
      ai_category: null,
      ai_priority: null,
      ai_summary: null,
      ai_suggestion: null,
      analysis_status: "FAILED",
      analysis_error: "LLM upstream unavailable",
      notification_status: "NONE",
      department_id: null,
      department_name: null,
      assignee_name: null,
      analysis_runs: [failedRun],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_FAILED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.effectiveRun, null);
    assert.equal(model.orderFacts, null);
    assert.equal(model.isRetainedFallback, false);
    assert.equal(model.overallStatus, "failed");

    assert.equal(stageByKey(model.stages, "tool_verification").status, "failed");
    assert.equal(stageByKey(model.stages, "fact_validation").status, "failed");
    assert.equal(stageByKey(model.stages, "routing_decision").status, "failed");
    assert.equal(stageByKey(model.stages, "alert_dispatch").status, "skipped");
  });

  it("flags UNKNOWN notification status with manual receiver verification guidance", () => {
    const run1 = makeRun({ id: 1, run_no: 1 });
    const detail = makeDetail({
      ai_priority: "高",
      notification_status: "UNKNOWN",
      notification_error: "ReadTimeout waiting for receiver",
      current_notification_attempt_id: 22,
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.overallStatus, "warning");
    const alertStage = stageByKey(model.stages, "alert_dispatch");
    assert.equal(alertStage.status, "warning");
    assert.ok(alertStage.summary.includes("人工核对"));
    assert.ok(alertStage.facts.some((fact) => fact.includes("UNKNOWN")));
    assert.ok(alertStage.facts.some((fact) => fact.includes("#22")));
  });

  it("surfaces denied enterprise tool access without throwing", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      priority: "中",
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A1002" },
          result: { denied: true, reason: "Order access denied" },
        }),
        makeToolCall({
          id: 2,
          seq_no: 2,
          tool_name: "query_payment",
          arguments: { order_id: "A1002" },
          result: { denied: true, reason: "Order access denied" },
        }),
      ],
    });
    const detail = makeDetail({
      ai_priority: "中",
      notification_status: "NONE",
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);

    assert.equal(model.orderFacts?.deniedReason, "Order access denied");
    assert.equal(model.orderFacts?.exists, null);
    assert.equal(model.overallStatus, "warning");

    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(toolStage.status, "warning");
    assert.ok(toolStage.summary.includes("Order access denied"));
    assert.equal(
      stageByKey(model.stages, "fact_validation").status,
      "warning",
    );
  });

  it("applies isRunning override cleanly to active stages while keeping SENT locked", () => {
    const run1 = makeRun({ id: 1, run_no: 1 });
    const detail = makeDetail({
      notification_status: "SENT",
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const modelRunningSent = buildTriagePipeline(detail, { isRunning: true });
    assert.equal(modelRunningSent.overallStatus, "running");
    assert.equal(
      stageByKey(modelRunningSent.stages, "order_resolution").status,
      "completed",
    );
    assert.equal(
      stageByKey(modelRunningSent.stages, "tool_verification").status,
      "running",
    );
    assert.equal(
      stageByKey(modelRunningSent.stages, "fact_validation").status,
      "running",
    );
    assert.equal(
      stageByKey(modelRunningSent.stages, "routing_decision").status,
      "running",
    );
    assert.equal(
      stageByKey(modelRunningSent.stages, "alert_dispatch").status,
      "completed",
    );

    const modelRunningNone = buildTriagePipeline(
      makeDetail({
        notification_status: "NONE",
        analysis_runs: [run1],
        ticket_events: detail.ticket_events,
      }),
      { isRunning: true },
    );
    assert.equal(
      stageByKey(modelRunningNone.stages, "alert_dispatch").status,
      "running",
    );
  });

  it("handles malformed or non-numeric payment fields safely and surfaces manual overrides", () => {
    const run1 = makeRun({
      id: 1,
      run_no: 1,
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_payment",
          arguments: { order_id: "A1002" },
          result: {
            exists: true,
            records: [
              {
                id: 7,
                amount_cents: "not-a-number",
                currency: null,
                status: "SUCCESS",
                paid_at: null,
              },
            ],
            successful_payment_count: 1,
            total_success_amount_cents: null,
            currency: "CNY",
          },
        }),
      ],
    });
    const detail = makeDetail({
      assignee_overridden: true,
      analysis_runs: [run1],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    const model = buildTriagePipeline(detail);
    assert.equal(model.orderFacts?.payments[0].amountFormatted, "金额未知");
    assert.equal(model.orderFacts?.totalSuccessAmountFormatted, null);
    const routingStage = stageByKey(model.stages, "routing_decision");
    assert.ok(routingStage.facts.some((fact) => fact.includes("人工改派")));
  });
});

describe("live triage pipeline reducer", () => {
  it("progresses stage by stage for a normal high-priority SENT stream and reconciles completed detail", () => {
    const initialDetail = makeDetail({
      ai_priority: "中",
      notification_status: "NONE",
      analysis_runs: [makeRun({ id: 1, run_no: 1, priority: "中" })],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    let state = createInitialLiveTriageState(initialDetail);
    let model = buildLiveTriagePipeline(state);
    assert.equal(model.overallStatus, "running");
    assert.equal(stageByKey(model.stages, "order_resolution").status, "running");
    assert.equal(stageByKey(model.stages, "tool_verification").status, "skipped");

    state = reduceLiveTriageEvent(state, {
      event: "order_resolved",
      data: {
        ticket_no: initialDetail.ticket_no,
        run_id: 2,
        run_no: 2,
        submitted_order_id: "A1002",
        effective_order_id: "A1002",
        order_source: "FIELD",
        order_candidates: ["A1002"],
        status: "resolved",
      },
    });
    model = buildLiveTriagePipeline(state);
    assert.equal(stageByKey(model.stages, "order_resolution").status, "completed");
    assert.equal(stageByKey(model.stages, "tool_verification").status, "running");

    state = reduceLiveTriageEvent(state, {
      event: "llm_started",
      data: { iteration: 1, model_name: "gpt-4o-mini" },
    });
    model = buildLiveTriagePipeline(state);
    const afterLlmTools = stageByKey(model.stages, "tool_verification");
    assert.equal(afterLlmTools.status, "running");
    assert.ok(afterLlmTools.facts.some((f) => f.includes("gpt-4o-mini")));

    state = reduceLiveTriageEvent(state, {
      event: "tool_called",
      data: {
        seq_no: 1,
        tool_name: "query_order",
        arguments: { order_id: "A1002" },
        status: "ok",
        latency_ms: 9,
        summary: "订单 A1002 状态：PAID",
        result: { exists: true, order_id: "A1002", status: "PAID" },
      },
    });
    state = reduceLiveTriageEvent(state, {
      event: "tool_called",
      data: {
        seq_no: 2,
        tool_name: "query_payment",
        arguments: { order_id: "A1002" },
        status: "ok",
        latency_ms: 15,
        summary: "订单 A1002 成功支付 2 笔，合计 598.00 CNY",
        result: {
          exists: true,
          order_id: "A1002",
          successful_payment_count: 2,
          total_success_amount_cents: 59800,
          currency: "CNY",
          records: [],
        },
      },
    });
    model = buildLiveTriagePipeline(state);
    const liveToolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(liveToolStage.status, "running");
    assert.equal(liveToolStage.latencyMs, 24);
    assert.equal(liveToolStage.liveToolCalls?.length, 2);

    state = reduceLiveTriageEvent(state, {
      event: "validation_completed",
      data: {
        valid: true,
        issues: [],
        category: "支付与退款",
        priority: "高",
        summary: "已核实订单 A1002 存在重复扣款。",
      },
    });
    model = buildLiveTriagePipeline(state);
    assert.equal(stageByKey(model.stages, "tool_verification").status, "completed");
    assert.equal(stageByKey(model.stages, "fact_validation").status, "completed");
    assert.equal(stageByKey(model.stages, "routing_decision").status, "running");

    state = reduceLiveTriageEvent(state, {
      event: "routing_applied",
      data: {
        priority: "高",
        category: "支付与退款",
        department_id: "after_sales",
        assigned_department: "售后服务部",
        assigned_owner: "王静",
        assignee_overridden: false,
      },
    });
    model = buildLiveTriagePipeline(state);
    assert.equal(stageByKey(model.stages, "routing_decision").status, "completed");
    assert.equal(stageByKey(model.stages, "alert_dispatch").status, "running");

    state = reduceLiveTriageEvent(state, {
      event: "notification_evaluated",
      data: {
        notification_status: "SENT",
        attempt_id: 11,
        attempted: true,
        reason: "high_priority_alert",
        http_status: 200,
        error_message: null,
        latency_ms: 42,
      },
    });
    model = buildLiveTriagePipeline(state);
    const liveAlert = stageByKey(model.stages, "alert_dispatch");
    assert.equal(liveAlert.status, "completed");
    assert.equal(liveAlert.latencyMs, 42);

    const finalDetail = makeDetail({
      latest_run_id: 2,
      ai_priority: "高",
      notification_status: "SENT",
      current_notification_attempt_id: 11,
      analysis_runs: [
        makeRun({ id: 1, run_no: 1 }),
        makeRun({
          id: 2,
          run_no: 2,
          trigger_type: "REANALYZE",
          tool_calls: [
            makeToolCall({
              id: 1,
              seq_no: 1,
              tool_name: "query_order",
              arguments: { order_id: "A1002" },
              result: { exists: true, order_id: "A1002", status: "PAID" },
              latency_ms: 9,
            }),
          ],
        }),
      ],
      notification_attempts: [
        {
          id: 11,
          event_type: "HIGH_PRIORITY_ALERT",
          trigger_type: "AUTO",
          destination_id: "feishu-after-sales",
          payload_text: "【紧急工单告警】",
          status: "SENT",
          http_status: 200,
          error_message: null,
          latency_ms: 42,
          created_at: "2026-11-27T01:05:00Z",
        },
      ],
      ticket_events: [
        ...initialDetail.ticket_events,
        {
          id: 2,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "operator",
          payload: { run_id: 2 },
          created_at: "2026-11-27T01:05:00Z",
        },
      ],
    });
    state = reduceLiveTriageEvent(state, {
      event: "completed",
      data: { detail: finalDetail },
    });
    model = buildLiveTriagePipeline(state, { receiverCount: 1 });
    assert.equal(state.isRunning, false);
    assert.equal(model.overallStatus, "completed");
    assert.equal(model.effectiveRun?.id, 2);
  });

  it("marks tool_verification warning when tool_called returns denied while keeping live running indicator", () => {
    const initialDetail = makeDetail({
      notification_status: "NONE",
      analysis_runs: [],
      ticket_events: [],
    });

    let state = createInitialLiveTriageState(initialDetail);
    state = reduceLiveTriageEvent(state, {
      event: "order_resolved",
      data: {
        ticket_no: initialDetail.ticket_no,
        run_id: 3,
        run_no: 2,
        submitted_order_id: "A1002",
        effective_order_id: "A1002",
        order_source: "FIELD",
        order_candidates: ["A1002"],
        status: "resolved",
      },
    });
    state = reduceLiveTriageEvent(state, {
      event: "tool_called",
      data: {
        seq_no: 1,
        tool_name: "query_order",
        arguments: { order_id: "A1002" },
        status: "denied",
        latency_ms: 4,
        summary: "Order access denied",
        result: { denied: true, reason: "Order access denied" },
      },
    });

    let model = buildLiveTriagePipeline(state);
    assert.equal(model.overallStatus, "running");
    const toolStage = stageByKey(model.stages, "tool_verification");
    assert.equal(toolStage.status, "warning");
    assert.equal(toolStage.liveToolCalls?.[0].status, "denied");

    state = reduceLiveTriageEvent(state, {
      event: "validation_completed",
      data: {
        valid: true,
        issues: [],
        category: "支付与退款",
        priority: "中",
        summary: "工具受限，保守定级。",
      },
    });
    model = buildLiveTriagePipeline(state);
    assert.equal(stageByKey(model.stages, "fact_validation").status, "warning");
  });

  it("handles missing-order (not_found) and ambiguous-order streams cleanly", () => {
    const missingDetail = makeDetail({
      submitted_order_id: "A9999",
      effective_order_id: "A9999",
      order_candidates: ["A9999"],
      notification_status: "NONE",
    });

    let missingState = createInitialLiveTriageState(missingDetail);
    missingState = reduceLiveTriageEvent(missingState, {
      event: "order_resolved",
      data: {
        ticket_no: missingDetail.ticket_no,
        run_id: 2,
        run_no: 2,
        submitted_order_id: "A9999",
        effective_order_id: "A9999",
        order_source: "FIELD",
        order_candidates: ["A9999"],
        status: "resolved",
      },
    });
    missingState = reduceLiveTriageEvent(missingState, {
      event: "tool_called",
      data: {
        seq_no: 1,
        tool_name: "query_order",
        arguments: { order_id: "A9999" },
        status: "not_found",
        latency_ms: 6,
        summary: "订单 A9999 不存在",
        result: { exists: false, order_id: "A9999" },
      },
    });
    missingState = reduceLiveTriageEvent(missingState, {
      event: "validation_completed",
      data: {
        valid: true,
        issues: [],
        category: "订单咨询",
        priority: "中",
        summary: "查无此单。",
      },
    });
    const missingModel = buildLiveTriagePipeline(missingState);
    assert.equal(stageByKey(missingModel.stages, "tool_verification").status, "warning");
    assert.equal(stageByKey(missingModel.stages, "fact_validation").status, "warning");

    const ambiguousDetail = makeDetail({
      submitted_order_id: "A1001",
      effective_order_id: null,
      order_source: "AMBIGUOUS",
      order_candidates: ["A1001", "A1002"],
      notification_status: "NONE",
    });
    let ambigState = createInitialLiveTriageState(ambiguousDetail);
    ambigState = reduceLiveTriageEvent(ambigState, {
      event: "order_resolved",
      data: {
        ticket_no: ambiguousDetail.ticket_no,
        run_id: 2,
        run_no: 2,
        submitted_order_id: "A1001",
        effective_order_id: null,
        order_source: "AMBIGUOUS",
        order_candidates: ["A1001", "A1002"],
        status: "ambiguous",
      },
    });
    ambigState = reduceLiveTriageEvent(ambigState, {
      event: "validation_completed",
      data: {
        valid: true,
        issues: [],
        category: "支付与退款",
        priority: "中",
        summary: "多单号待客户澄清。",
      },
    });
    const ambigModel = buildLiveTriagePipeline(ambigState);
    assert.equal(stageByKey(ambigModel.stages, "order_resolution").status, "warning");
    assert.equal(stageByKey(ambigModel.stages, "tool_verification").status, "skipped");
    assert.equal(stageByKey(ambigModel.stages, "fact_validation").status, "warning");
  });

  it("handles validation failure and mid-run failure while preserving prior effective snapshot", () => {
    const priorRun = makeRun({
      id: 1,
      run_no: 1,
      tool_calls: [
        makeToolCall({
          id: 1,
          seq_no: 1,
          tool_name: "query_order",
          arguments: { order_id: "A1002" },
          result: { exists: true, order_id: "A1002", status: "PAID" },
        }),
      ],
    });
    const baseDetail = makeDetail({
      analysis_runs: [priorRun],
      ticket_events: [
        {
          id: 1,
          event_type: "ANALYSIS_SUCCEEDED",
          actor: "system",
          payload: { run_id: 1 },
          created_at: "2026-11-27T01:00:02Z",
        },
      ],
    });

    let state = createInitialLiveTriageState(baseDetail);
    state = reduceLiveTriageEvent(state, {
      event: "order_resolved",
      data: {
        ticket_no: baseDetail.ticket_no,
        run_id: 2,
        run_no: 2,
        submitted_order_id: "A1002",
        effective_order_id: "A1002",
        order_source: "FIELD",
        order_candidates: ["A1002"],
        status: "resolved",
      },
    });
    state = reduceLiveTriageEvent(state, {
      event: "validation_completed",
      data: {
        valid: false,
        issues: ["Hallucinated refund status"],
        summary: "校验未通过：Hallucinated refund status",
      },
    });

    let model = buildLiveTriagePipeline(state);
    assert.equal(stageByKey(model.stages, "fact_validation").status, "failed");
    assert.equal(stageByKey(model.stages, "routing_decision").status, "failed");

    const failedRun = makeRun({
      id: 2,
      run_no: 2,
      trigger_type: "REANALYZE",
      status: "FAILED",
      error_message: "Hallucinated refund status",
      tool_calls: [],
    });
    const reconciledFailureDetail = makeDetail({
      latest_run_id: 2,
      analysis_status: "FAILED",
      analysis_error: "Hallucinated refund status",
      analysis_runs: [priorRun, failedRun],
      ticket_events: [
        ...baseDetail.ticket_events,
        {
          id: 2,
          event_type: "ANALYSIS_FAILED",
          actor: "operator",
          payload: { run_id: 2 },
          created_at: "2026-11-27T01:05:00Z",
        },
      ],
    });
    state = reduceLiveTriageEvent(state, {
      event: "failed",
      data: {
        error_message: "Hallucinated refund status",
        detail: reconciledFailureDetail,
      },
    });
    model = buildLiveTriagePipeline(state);
    assert.equal(state.isRunning, false);
    assert.equal(model.isRetainedFallback, true);
    assert.equal(model.effectiveRun?.id, 1);
    assert.equal(model.latestRun?.id, 2);

    // Mid-run failure with no prior effective snapshot invents zero facts.
    const emptyBase = makeDetail({
      ai_category: null,
      ai_priority: null,
      ai_summary: null,
      ai_suggestion: null,
      analysis_status: "FAILED",
      department_id: null,
      department_name: null,
      assignee_name: null,
      notification_status: "NONE",
      analysis_runs: [],
      ticket_events: [],
    });
    let midFailState = createInitialLiveTriageState(emptyBase);
    midFailState = reduceLiveTriageEvent(midFailState, {
      event: "llm_started",
      data: { iteration: 1, model_name: "gpt-4o-mini" },
    });
    midFailState = reduceLiveTriageEvent(midFailState, {
      event: "failed",
      data: {
        error_message: "Model timeout",
        detail: makeDetail({
          ...emptyBase,
          latest_run_id: 1,
          analysis_error: "Model timeout",
          analysis_runs: [
            makeRun({ id: 1, run_no: 1, status: "FAILED", error_message: "Model timeout" }),
          ],
        }),
      },
    });
    const midFailModel = buildLiveTriagePipeline(midFailState);
    assert.equal(midFailModel.isRetainedFallback, false);
    assert.equal(midFailModel.effectiveRun, null);
    assert.equal(midFailModel.overallStatus, "failed");
  });
});
