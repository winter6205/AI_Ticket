import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { extractOrderCandidates } from "./orderParser.ts";

describe("extractOrderCandidates", () => {
  it("prioritizes trimmed uppercased order_id field and deduplicates description matches in encounter order", () => {
    const result = extractOrderCandidates(" a1001 ", "核对a1002，A1001");
    assert.deepEqual(result, ["A1001", "A1002"]);
  });

  it("ignores order-like substrings adjacent to ASCII letters or digits", () => {
    assert.deepEqual(extractOrderCandidates("", "请查XA1002Z以及1A1001和A1003B"), []);
  });

  it("treats Chinese characters and punctuation as valid delimiters", () => {
    const result = extractOrderCandidates(
      null,
      "我的订单a1002，还有一个订单是A1001！另外（a1003）。",
    );
    assert.deepEqual(result, ["A1002", "A1001", "A1003"]);
  });

  it("handles empty, whitespace-only, and undefined inputs safely", () => {
    assert.deepEqual(extractOrderCandidates(undefined, ""), []);
    assert.deepEqual(extractOrderCandidates("   ", "   "), []);
    assert.deepEqual(extractOrderCandidates(" a1005 ", ""), ["A1005"]);
  });

  it("deduplicates repeated matches within the description", () => {
    const result = extractOrderCandidates(
      undefined,
      "A1002 重复扣款，请核实 a1002 和 A1001 以及 A1002",
    );
    assert.deepEqual(result, ["A1002", "A1001"]);
  });
});
