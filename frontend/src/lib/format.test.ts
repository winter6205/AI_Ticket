import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatEventType } from "./format.ts";

describe("formatEventType", () => {
  it("maps NOTIFICATION_RETRY_REQUESTED and ANALYSIS_REQUESTED to Chinese labels", () => {
    assert.equal(formatEventType("NOTIFICATION_RETRY_REQUESTED"), "人工重试通知");
    assert.equal(formatEventType("ANALYSIS_REQUESTED"), "触发重新分析");
  });

  it("keeps NOTIFICATION_RETRIED alias and returns unknown types unchanged", () => {
    assert.equal(formatEventType("NOTIFICATION_RETRIED"), "人工重试通知");
    assert.equal(formatEventType("CUSTOM_EVENT"), "CUSTOM_EVENT");
  });
});
