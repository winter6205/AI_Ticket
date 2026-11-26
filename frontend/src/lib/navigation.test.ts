import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { sanitizeNextPath } from "./navigation.ts";

describe("sanitizeNextPath", () => {
  it("keeps same-origin absolute paths with query strings", () => {
    assert.equal(sanitizeNextPath("/admin"), "/admin");
    assert.equal(
      sanitizeNextPath("/admin/tickets/TKT-20261126-0001?tab=audit"),
      "/admin/tickets/TKT-20261126-0001?tab=audit",
    );
    assert.equal(sanitizeNextPath("/login"), "/login");
  });

  it("rejects missing, relative, and protocol-relative destinations", () => {
    for (const raw of [null, undefined, "", "admin", "https://evil.example", "//evil.example", "///evil.example"]) {
      assert.equal(sanitizeNextPath(raw), "", String(raw));
    }
  });

  it("rejects backslash and control-character inputs browsers may normalize", () => {
    for (const raw of ["/\\evil.example", "/admin\\..\\evil", "/admin\nnext", "/\u0000admin"]) {
      assert.equal(sanitizeNextPath(raw), "", JSON.stringify(raw));
    }
  });
});
