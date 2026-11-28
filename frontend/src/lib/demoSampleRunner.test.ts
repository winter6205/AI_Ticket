import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { getDemoQuickFillPreset } from "./demoPresets.ts";
import {
  DEMO_SAMPLES,
  createDemoSampleSteps,
  demoSampleAcceptedLabel,
  isDemoSampleRunActive,
  runDemoSampleIntake,
} from "./demoSampleRunner.ts";
import {
  AMBIGUOUS_TRANSPORT_ERROR_NAME,
  type CreateTicketPayload,
  type CreateTicketResult,
} from "./types.ts";

class SampleApiError extends Error {
  readonly detail: string;

  constructor(detail: string) {
    super(detail);
    this.name = "SampleApiError";
    this.detail = detail;
  }
}

function ticketResult(
  ticketNo: string,
  payload: CreateTicketPayload,
): CreateTicketResult {
  return {
    ticket: {
      ticket_no: ticketNo,
      customer_name: payload.customer_name,
      description: payload.description,
      order_id: payload.order_id ?? null,
      status: "待处理",
      public_reply: null,
      created_at: "2026-11-28T09:00:00+00:00",
      updated_at: "2026-11-28T09:00:00+00:00",
    },
    replayed: false,
  };
}

describe("demo sample definitions", () => {
  it("defines A1002 then A1001 with the shared customer payment presets and pending steps", () => {
    assert.deepEqual(
      DEMO_SAMPLES.map((sample) => sample.key),
      ["A1002", "A1001"],
    );
    const presets = {
      A1002: getDemoQuickFillPreset("duplicate_charge_a1002"),
      A1001: getDemoQuickFillPreset("duplicate_charge_a1001"),
    };
    for (const sample of DEMO_SAMPLES) {
      const preset = presets[sample.key];
      assert.equal(sample.orderId, sample.key);
      assert.equal(sample.customerName, preset.customerName);
      assert.equal(sample.customerEmail, preset.customerEmail);
      assert.equal(sample.description, preset.description);
      assert.equal(preset.orderId, sample.key);
      assert.ok(sample.customerEmail.endsWith("@example.test"));
      assert.ok(sample.description.length >= 5 && sample.description.length <= 2000);
      assert.ok(sample.customerName.length >= 1 && sample.customerName.length <= 64);
      assert.ok(sample.orderId.length <= 32);
    }

    const steps = createDemoSampleSteps();
    assert.deepEqual(
      steps.map((step) => [step.key, step.status, step.ticketNo]),
      [
        ["A1002", "pending", null],
        ["A1001", "pending", null],
      ],
    );
    assert.notEqual(createDemoSampleSteps(), steps);
  });
});

describe("demo sample progress copy", () => {
  it("labels an accepted sample with its real ticket number", () => {
    assert.equal(demoSampleAcceptedLabel("TKT-20261128-0001"), "已受理 #TKT-20261128-0001");
    assert.equal(demoSampleAcceptedLabel(null), "已受理（未返回工单号）");
  });
});

describe("runDemoSampleIntake", () => {
  it("submits A1002 then A1001 sequentially and reports live step progress", async () => {
    const calls: CreateTicketPayload[] = [];
    const snapshots: string[][] = [];

    const result = await runDemoSampleIntake({
      createTicket: async (payload) => {
        calls.push(payload);
        return ticketResult(`TKT-${payload.order_id}`, payload);
      },
      generateSubmissionId: () => `submission-${calls.length + 1}`,
      onProgress: (steps) => {
        snapshots.push(steps.map((step) => `${step.key}:${step.status}`));
      },
    });

    assert.deepEqual(
      calls.map((payload) => payload.order_id),
      ["A1002", "A1001"],
    );
    assert.equal(calls[0].customer_name, DEMO_SAMPLES[0].customerName);
    assert.equal(calls[0].customer_email, DEMO_SAMPLES[0].customerEmail);
    assert.equal(calls[0].description, DEMO_SAMPLES[0].description);
    assert.equal(calls[1].description, DEMO_SAMPLES[1].description);

    assert.equal(result.status, "completed");
    assert.deepEqual(
      result.steps.map((step) => step.status),
      ["succeeded", "succeeded"],
    );
    assert.deepEqual(
      result.steps.map((step) => step.ticketNo),
      ["TKT-A1002", "TKT-A1001"],
    );
    assert.equal(result.succeededCount, 2);
    assert.equal(result.failedCount, 0);
    assert.equal(result.error, null);

    assert.deepEqual(snapshots[0], ["A1002:pending", "A1001:pending"]);
    assert.ok(
      snapshots.some(
        (snapshot) =>
          snapshot[0] === "A1002:running" && snapshot[1] === "A1001:pending",
      ),
    );
    assert.deepEqual(snapshots.at(-1), [
      "A1002:succeeded",
      "A1001:succeeded",
    ]);
  });

  it("generates a fresh submission_id for every sample and every run", async () => {
    const submittedIds: string[] = [];
    const createTicket = async (payload: CreateTicketPayload) => {
      submittedIds.push(payload.submission_id);
      return ticketResult(`TKT-${payload.order_id}`, payload);
    };
    const generateSubmissionId = () => `id-${submittedIds.length + 1}`;

    await runDemoSampleIntake({ createTicket, generateSubmissionId });
    await runDemoSampleIntake({ createTicket, generateSubmissionId });

    assert.equal(submittedIds.length, 4);
    assert.equal(new Set(submittedIds).size, 4);
    assert.notEqual(submittedIds[0], submittedIds[2]);
  });

  it("stops on the second sample failure while keeping the first success and the real error detail", async () => {
    const calls: CreateTicketPayload[] = [];

    const result = await runDemoSampleIntake({
      createTicket: async (payload) => {
        calls.push(payload);
        if (payload.order_id === "A1001") {
          throw new SampleApiError("上游分析服务返回 502，示例提交失败。");
        }
        return ticketResult("TKT-20261128-0001", payload);
      },
      generateSubmissionId: () => `submission-${calls.length + 1}`,
    });

    assert.equal(result.status, "failed");
    assert.equal(calls.length, 2);
    assert.deepEqual(
      result.steps.map((step) => step.status),
      ["succeeded", "failed"],
    );
    assert.equal(result.steps[0].ticketNo, "TKT-20261128-0001");
    assert.equal(result.steps[1].ticketNo, null);
    assert.equal(result.steps[1].error, "上游分析服务返回 502，示例提交失败。");
    assert.equal(result.succeededCount, 1);
    assert.equal(result.failedCount, 1);
    assert.equal(result.error, "上游分析服务返回 502，示例提交失败。");
    assert.equal(isDemoSampleRunActive(), false);
  });

  it("fails fast on the first sample, leaves the second pending, and uses Error.message", async () => {
    let callCount = 0;

    const result = await runDemoSampleIntake({
      createTicket: async () => {
        callCount += 1;
        throw new Error("网络连接中断");
      },
      generateSubmissionId: () => "submission-fixed",
    });

    assert.equal(callCount, 1);
    assert.equal(result.status, "failed");
    assert.deepEqual(
      result.steps.map((step) => step.status),
      ["failed", "pending"],
    );
    assert.equal(result.steps[0].error, "网络连接中断");
    assert.equal(result.error, "网络连接中断");
    assert.equal(result.succeededCount, 0);
    assert.equal(result.failedCount, 1);
  });

  it("flags an ambiguous transport outcome as unconfirmed and warns against duplicate submission", async () => {
    const ambiguous = new Error(
      "服务网关返回 502，提交结果暂未确认。请使用原凭证重试以安全恢复回执。",
    );
    ambiguous.name = AMBIGUOUS_TRANSPORT_ERROR_NAME;

    const result = await runDemoSampleIntake({
      createTicket: async () => {
        throw ambiguous;
      },
      generateSubmissionId: () => "submission-ambiguous",
    });

    assert.equal(result.status, "failed");
    assert.equal(result.steps[0].status, "failed");
    assert.ok(result.error?.includes("提交结果暂未确认"));
    assert.ok(result.error?.includes("不要重复提交"));
  });

  it("rejects a concurrent run without starting parallel submissions", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const calls: CreateTicketPayload[] = [];
    const createTicket = async (payload: CreateTicketPayload) => {
      calls.push(payload);
      await gate;
      return ticketResult(`TKT-${payload.order_id}`, payload);
    };

    const firstRun = runDemoSampleIntake({
      createTicket,
      generateSubmissionId: () => "submission-concurrent",
    });
    assert.equal(isDemoSampleRunActive(), true);

    const secondResult = await runDemoSampleIntake({
      createTicket,
      generateSubmissionId: () => "submission-concurrent",
    });

    assert.equal(secondResult.status, "busy");
    assert.ok(secondResult.error.length > 0);
    assert.equal(calls.length, 1);

    release();
    const firstResult = await firstRun;
    assert.equal(firstResult.status, "completed");
    assert.equal(calls.length, 2);
    assert.equal(isDemoSampleRunActive(), false);
  });
});
