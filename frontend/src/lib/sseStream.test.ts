import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  parseReanalysisEventsFromChunks,
  parseSseChunks,
  parseSseEvent,
  SseParser,
} from "./sseStream.ts";

describe("SseParser", () => {
  it("parses multiple events delivered in a single chunk", () => {
    const chunk = [
      'event: llm_started\ndata: {"iteration":1,"model_name":"gpt-4o-mini"}\n\n',
      'event: tool_called\ndata: {"seq_no":1,"tool_name":"query_order","arguments":{"order_id":"A1002"},"status":"ok","latency_ms":12,"summary":"订单 A1002 状态：PAID","result":{"exists":true}}\n\n',
    ].join("");

    const frames = parseSseChunks([chunk]);
    assert.equal(frames.length, 2);
    assert.equal(frames[0].event, "llm_started");
    assert.equal(frames[1].event, "tool_called");

    const events = parseReanalysisEventsFromChunks([chunk]);
    assert.equal(events.length, 2);
    assert.equal(events[0].event, "llm_started");
    if (events[0].event === "llm_started") {
      assert.equal(events[0].data.iteration, 1);
      assert.equal(events[0].data.model_name, "gpt-4o-mini");
    }
    assert.equal(events[1].event, "tool_called");
    if (events[1].event === "tool_called") {
      assert.equal(events[1].data.seq_no, 1);
      assert.equal(events[1].data.latency_ms, 12);
    }
  });

  it("reassembles events split mid-header, mid-JSON, and mid-UTF-8 text", () => {
    const full =
      'event: order_resolved\ndata: {"ticket_no":"TKT-1","run_id":3,"run_no":2,"submitted_order_id":"A1002","effective_order_id":"A1002","order_source":"FIELD","order_candidates":["A1002"],"status":"resolved"}\n\n' +
      'event: validation_completed\ndata: {"valid":true,"issues":[],"category":"支付与退款","priority":"高","summary":"订单重复扣款需立即核实。"}\n\n';

    const chunks: string[] = [];
    for (let i = 0; i < full.length; i += 5) {
      chunks.push(full.slice(i, i + 5));
    }

    const events = parseReanalysisEventsFromChunks(chunks);
    assert.equal(events.length, 2);
    assert.equal(events[0].event, "order_resolved");
    assert.equal(events[1].event, "validation_completed");
    if (events[1].event === "validation_completed") {
      assert.equal(events[1].data.summary, "订单重复扣款需立即核实。");
      assert.equal(events[1].data.priority, "高");
    }
  });

  it("handles CRLF, bare CR, and CRLF split across chunk boundaries without phantom blank lines", () => {
    const chunks = [
      "event: llm_started\r",
      '\ndata: {"iteration":1,"model_name":"m1"}\r',
      "\n\r",
      "\n: keepalive comment\r\n",
      "event: routing_applied\r\n",
      'data: {"priority":"中","category":"物流","department_id":"ops","assigned_department":"物流部","assigned_owner":"李明","assignee_overridden":false}\r',
      "\n\r\n",
    ];

    const frames = parseSseChunks(chunks);
    assert.equal(frames.length, 2);
    assert.equal(frames[0].event, "llm_started");
    assert.equal(frames[1].event, "routing_applied");

    const events = parseReanalysisEventsFromChunks(chunks);
    assert.equal(events.length, 2);
    if (events[1].event === "routing_applied") {
      assert.equal(events[1].data.assigned_department, "物流部");
    }
  });

  it("joins multi-line data fields and ignores comments", () => {
    const parser = new SseParser();
    const frames = [
      ...parser.feed(": initial keepalive\n"),
      ...parser.feed("event: message\n"),
      ...parser.feed('data: {"a":\n'),
      ...parser.feed('data: 1}\n\n'),
      ...parser.flush(),
    ];

    assert.equal(frames.length, 1);
    assert.equal(frames[0].event, "message");
    assert.equal(frames[0].data, '{"a":\n1}');
  });

  it("flushes a complete trailing frame when stream ends without a final blank line", () => {
    const parser = new SseParser();
    const initial = parser.feed(
      'event: notification_evaluated\ndata: {"notification_status":"SENT","attempt_id":9,"attempted":true,"reason":"high_priority_alert","http_status":200,"error_message":null,"latency_ms":38}\n',
    );
    assert.equal(initial.length, 0);

    const flushed = parser.flush();
    assert.equal(flushed.length, 1);
    const parsed = parseSseEvent(flushed[0]);
    assert.ok(parsed);
    assert.equal(parsed.event, "notification_evaluated");
    if (parsed.event === "notification_evaluated") {
      assert.equal(parsed.data.notification_status, "SENT");
      assert.equal(parsed.data.latency_ms, 38);
    }
  });

  it("ignores unknown event types and malformed JSON frames safely", () => {
    assert.equal(
      parseSseEvent({ event: "ping", data: '{"ok":true}' }),
      null,
    );
    assert.equal(
      parseSseEvent({ event: "llm_started", data: '{"iteration":' }),
      null,
    );
    assert.equal(
      parseSseEvent({ event: "completed", data: '{"detail":null}' }),
      null,
    );
  });
});
