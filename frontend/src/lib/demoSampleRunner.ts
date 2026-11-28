/**
 * Demo-only live sample intake runner: submits A1002 and A1001 sequentially
 * through the real public ticket API with fresh submission ids. It never
 * fabricates tickets, never runs on import, and rejects concurrent runs.
 */
import {
  getDemoQuickFillPreset,
  type DemoQuickFillPresetId,
} from "./demoPresets.ts";
import {
  AMBIGUOUS_TRANSPORT_ERROR_NAME,
  type CreateTicketPayload,
  type CreateTicketResult,
} from "./types.ts";

export type DemoSampleKey = "A1002" | "A1001";
export type DemoSampleStepStatus = "pending" | "running" | "succeeded" | "failed";

export interface DemoSampleDefinition {
  key: DemoSampleKey;
  label: string;
  orderId: DemoSampleKey;
  customerName: string;
  customerEmail: string;
  description: string;
}

export interface DemoSampleStep {
  key: DemoSampleKey;
  orderId: DemoSampleKey;
  label: string;
  status: DemoSampleStepStatus;
  ticketNo: string | null;
  error: string | null;
}

export type DemoSampleRunResult =
  | {
      status: "busy";
      steps: DemoSampleStep[];
      succeededCount: number;
      failedCount: number;
      error: string;
    }
  | {
      status: "completed";
      steps: DemoSampleStep[];
      succeededCount: number;
      failedCount: number;
      error: null;
    }
  | {
      status: "failed";
      steps: DemoSampleStep[];
      succeededCount: number;
      failedCount: number;
      error: string;
    };

export interface DemoSampleIntakeOptions {
  createTicket?: (payload: CreateTicketPayload) => Promise<CreateTicketResult>;
  generateSubmissionId?: () => string;
  onProgress?: (steps: readonly DemoSampleStep[]) => void;
}

export const DEMO_SAMPLE_BUSY_MESSAGE =
  "示例提交正在进行中，请等待当前批次完成。";

function paymentSample(
  key: DemoSampleKey,
  presetId: DemoQuickFillPresetId,
): DemoSampleDefinition {
  const preset = getDemoQuickFillPreset(presetId);
  return {
    key,
    label: preset.label,
    orderId: key,
    customerName: preset.customerName,
    customerEmail: preset.customerEmail,
    description: preset.description,
  };
}

/** Admin shortcut order: the A1002 duplicate charge, then the A1001 single charge. */
export const DEMO_SAMPLES: readonly DemoSampleDefinition[] = [
  paymentSample("A1002", "duplicate_charge_a1002"),
  paymentSample("A1001", "duplicate_charge_a1001"),
];

let activeRun = false;
let defaultTools: IntakeTools | null = null;

interface IntakeTools {
  createTicket: (payload: CreateTicketPayload) => Promise<CreateTicketResult>;
  generateSubmissionId: () => string;
}

function stepRecord(
  sample: DemoSampleDefinition,
  status: DemoSampleStepStatus,
  ticketNo: string | null = null,
  error: string | null = null,
): DemoSampleStep {
  return {
    key: sample.key,
    orderId: sample.orderId,
    label: sample.label,
    status,
    ticketNo,
    error,
  };
}

/** Returns a fresh pending-step snapshot for the two demo samples. */
export function createDemoSampleSteps(): DemoSampleStep[] {
  return DEMO_SAMPLES.map((sample) => stepRecord(sample, "pending"));
}

/** Success label for one demo step; the ticket number comes from the real receipt. */
export function demoSampleAcceptedLabel(ticketNo: string | null): string {
  return ticketNo ? `已受理 #${ticketNo}` : "已受理（未返回工单号）";
}

/** True while a demo sample intake run is in flight in this browser session. */
export function isDemoSampleRunActive(): boolean {
  return activeRun;
}

type SampleSubmitOutcome =
  | { ok: true; ticketNo: string }
  | { ok: false; error: string };

async function submitSample(
  sample: DemoSampleDefinition,
  tools: IntakeTools,
): Promise<SampleSubmitOutcome> {
  const payload: CreateTicketPayload = {
    submission_id: tools.generateSubmissionId(),
    customer_name: sample.customerName,
    customer_email: sample.customerEmail,
    description: sample.description,
    order_id: sample.orderId,
  };
  try {
    const result = await tools.createTicket(payload);
    return { ok: true, ticketNo: result.ticket.ticket_no };
  } catch (error) {
    return { ok: false, error: readFailureMessage(error) };
  }
}

/**
 * Submits the two demo samples in order through the real intake endpoint and
 * stops at the first failure. A concurrent call returns a busy result without
 * starting parallel submissions.
 */
export async function runDemoSampleIntake(
  options: DemoSampleIntakeOptions = {},
): Promise<DemoSampleRunResult> {
  if (activeRun) {
    return {
      status: "busy",
      steps: [],
      succeededCount: 0,
      failedCount: 0,
      error: DEMO_SAMPLE_BUSY_MESSAGE,
    };
  }

  activeRun = true;
  try {
    const tools = await resolveIntakeTools(options);
    const steps = createDemoSampleSteps();
    const emitProgress = () => {
      options.onProgress?.(steps.map((step) => ({ ...step })));
    };
    emitProgress();

    for (let index = 0; index < DEMO_SAMPLES.length; index += 1) {
      const sample = DEMO_SAMPLES[index];
      steps[index] = stepRecord(sample, "running");
      emitProgress();

      const outcome = await submitSample(sample, tools);
      if (!outcome.ok) {
        steps[index] = stepRecord(sample, "failed", null, outcome.error);
        emitProgress();
        return summarizeRun(steps, outcome.error);
      }
      steps[index] = stepRecord(sample, "succeeded", outcome.ticketNo);
      emitProgress();
    }

    return summarizeRun(steps, null);
  } finally {
    activeRun = false;
  }
}

async function resolveIntakeTools(
  options: DemoSampleIntakeOptions,
): Promise<IntakeTools> {
  if (options.createTicket && options.generateSubmissionId) {
    return {
      createTicket: options.createTicket,
      generateSubmissionId: options.generateSubmissionId,
    };
  }

  if (!defaultTools) {
    const api = await import("./api");
    defaultTools = {
      createTicket: api.createPublicTicket,
      generateSubmissionId: api.generateSubmissionId,
    };
  }

  return {
    createTicket: options.createTicket ?? defaultTools.createTicket,
    generateSubmissionId: options.generateSubmissionId ?? defaultTools.generateSubmissionId,
  };
}

function readFailureMessage(error: unknown): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim().length > 0) {
      return detail;
    }
  }
  if (error instanceof Error && error.message.trim().length > 0) {
    if (error.name === AMBIGUOUS_TRANSPORT_ERROR_NAME) {
      return `${error.message}（演示示例不会自动重试；请以刷新后的工单列表为准，不要重复提交。）`;
    }
    return error.message;
  }
  // EXIT: Thrown value has no readable detail or message; surface a generic retry hint.
  return "提交失败，请稍后重试。";
}

function summarizeRun(
  steps: DemoSampleStep[],
  failure: string | null,
): DemoSampleRunResult {
  const succeededCount = steps.filter(
    (step) => step.status === "succeeded",
  ).length;
  const failedCount = steps.filter((step) => step.status === "failed").length;
  if (failure === null) {
    return { status: "completed", steps, succeededCount, failedCount, error: null };
  }
  return { status: "failed", steps, succeededCount, failedCount, error: failure };
}
