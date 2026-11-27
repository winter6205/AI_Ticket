import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  countAttentionItems,
  filterItemsByQueue,
  needsOperatorAttention,
} from "./adminQueue.ts";
import type { AdminTicketListItem } from "./types.ts";

function makeTicketItem(
  overrides: Partial<AdminTicketListItem> = {},
): AdminTicketListItem {
  return {
    ticket_no: "TKT-20261127-0001",
    customer_name: "张敏",
    customer_email: "zhangmin@example.com",
    description: "测试工单描述",
    submitted_order_id: "A1001",
    effective_order_id: "A1001",
    order_source: "FIELD",
    status: "待处理",
    ai_category: "账单与支付",
    ai_priority: "中",
    ai_summary: "摘要内容",
    analysis_status: "SUCCEEDED",
    analysis_error: null,
    department_id: "billing",
    department_name: "财务与退款组",
    assignee_name: "李静",
    notification_status: "NONE",
    created_at: "2026-11-27T01:00:00Z",
    updated_at: "2026-11-27T01:00:00Z",
    ...overrides,
  };
}

describe("needsOperatorAttention", () => {
  it("returns false for normal succeeded items with NONE, SENT, or SENDING notifications", () => {
    assert.equal(
      needsOperatorAttention({
        analysis_status: "SUCCEEDED",
        notification_status: "NONE",
      }),
      false,
    );
    assert.equal(
      needsOperatorAttention({
        analysis_status: "SUCCEEDED",
        notification_status: "SENT",
      }),
      false,
    );
    assert.equal(
      needsOperatorAttention({
        analysis_status: "PENDING",
        notification_status: "SENDING",
      }),
      false,
    );
  });

  it("returns true when analysis_status is FAILED", () => {
    assert.equal(
      needsOperatorAttention({
        analysis_status: "FAILED",
        notification_status: "NONE",
      }),
      true,
    );
  });

  it("returns true when notification_status is FAILED or UNKNOWN", () => {
    assert.equal(
      needsOperatorAttention({
        analysis_status: "SUCCEEDED",
        notification_status: "FAILED",
      }),
      true,
    );
    assert.equal(
      needsOperatorAttention({
        analysis_status: "SUCCEEDED",
        notification_status: "UNKNOWN",
      }),
      true,
    );
  });
});

describe("filterItemsByQueue", () => {
  const normalMedium = makeTicketItem({
    ticket_no: "TKT-001",
    ai_priority: "中",
    analysis_status: "SUCCEEDED",
    notification_status: "NONE",
  });
  const urgentSent = makeTicketItem({
    ticket_no: "TKT-002",
    ai_priority: "高",
    analysis_status: "SUCCEEDED",
    notification_status: "SENT",
  });
  const failedAnalysis = makeTicketItem({
    ticket_no: "TKT-003",
    ai_priority: null,
    analysis_status: "FAILED",
    notification_status: "NONE",
  });
  const failedNotification = makeTicketItem({
    ticket_no: "TKT-004",
    ai_priority: "高",
    analysis_status: "SUCCEEDED",
    notification_status: "FAILED",
  });
  const unknownNotification = makeTicketItem({
    ticket_no: "TKT-005",
    ai_priority: "高",
    analysis_status: "SUCCEEDED",
    notification_status: "UNKNOWN",
  });
  const sampleItems = [
    normalMedium,
    urgentSent,
    failedAnalysis,
    failedNotification,
    unknownNotification,
  ];

  it("returns empty list across all queue tabs when input is empty", () => {
    assert.deepEqual(filterItemsByQueue([], "all"), []);
    assert.deepEqual(filterItemsByQueue([], "urgent"), []);
    assert.deepEqual(filterItemsByQueue([], "attention"), []);
    assert.equal(countAttentionItems([]), 0);
  });

  it("passes through all items for the 'all' tab", () => {
    assert.deepEqual(
      filterItemsByQueue(sampleItems, "all").map((item) => item.ticket_no),
      ["TKT-001", "TKT-002", "TKT-003", "TKT-004", "TKT-005"],
    );
  });

  it("filters only high-priority items for the 'urgent' tab", () => {
    assert.deepEqual(
      filterItemsByQueue(sampleItems, "urgent").map((item) => item.ticket_no),
      ["TKT-002", "TKT-004", "TKT-005"],
    );
  });

  it("filters failed analysis and FAILED/UNKNOWN notifications for the 'attention' tab", () => {
    assert.deepEqual(
      filterItemsByQueue(sampleItems, "attention").map((item) => item.ticket_no),
      ["TKT-003", "TKT-004", "TKT-005"],
    );
    assert.equal(countAttentionItems(sampleItems), 3);
  });
});
