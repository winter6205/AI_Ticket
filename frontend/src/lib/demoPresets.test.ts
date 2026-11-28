import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  DEMO_QUICK_FILL_PRESETS,
  getDemoQuickFillPreset,
  type DemoQuickFillPresetId,
} from "./demoPresets.ts";
import { DEMO_SAMPLES } from "./demoSampleRunner.ts";

describe("demo quick-fill presets", () => {
  it("offers five editable scenarios with distinct fictional contacts", () => {
    assert.deepEqual(
      DEMO_QUICK_FILL_PRESETS.map((preset) => preset.id),
      [
        "bulk_purchase",
        "duplicate_charge_a1002",
        "duplicate_charge_a1001",
        "logistics_a9999",
        "checkout_outage",
      ],
    );

    const names = new Set(DEMO_QUICK_FILL_PRESETS.map((preset) => preset.customerName));
    const emails = new Set(DEMO_QUICK_FILL_PRESETS.map((preset) => preset.customerEmail));
    assert.equal(names.size, DEMO_QUICK_FILL_PRESETS.length);
    assert.equal(emails.size, DEMO_QUICK_FILL_PRESETS.length);
    for (const preset of DEMO_QUICK_FILL_PRESETS) {
      assert.ok(preset.customerEmail.endsWith("@example.test"));
      assert.ok(preset.description.length >= 5 && preset.description.length <= 2000);
      assert.ok(preset.customerName.length >= 1 && preset.customerName.length <= 64);
      assert.ok(preset.orderId.length <= 32);
    }
  });

  it("keeps the approved order source for each scenario", () => {
    assert.equal(getDemoQuickFillPreset("bulk_purchase").orderId, "");
    assert.equal(getDemoQuickFillPreset("duplicate_charge_a1002").orderId, "A1002");
    assert.equal(getDemoQuickFillPreset("duplicate_charge_a1001").orderId, "A1001");
    assert.equal(getDemoQuickFillPreset("logistics_a9999").orderId, "");
    assert.match(
      getDemoQuickFillPreset("logistics_a9999").description,
      /A9999/,
    );
    assert.equal(getDemoQuickFillPreset("checkout_outage").orderId, "");
    assert.equal(getDemoQuickFillPreset("checkout_outage").scenario, "technical");
  });

  it("uses the same payment input in the customer and admin entry points", () => {
    for (const sample of DEMO_SAMPLES) {
      const preset = getDemoQuickFillPreset(
        sample.key === "A1002"
          ? "duplicate_charge_a1002"
          : "duplicate_charge_a1001",
      );
      assert.equal(sample.customerName, preset.customerName);
      assert.equal(sample.customerEmail, preset.customerEmail);
      assert.equal(sample.description, preset.description);
      assert.equal(preset.orderId, sample.orderId);
    }
  });

  it("keeps the approved distinguishing copy for each scenario", () => {
    const expectedKeywords: Record<DemoQuickFillPresetId, readonly string[]> = {
      bulk_purchase: ["50 件", "批发价", "最低起订量"],
      duplicate_charge_a1002: ["两笔金额一样", "扣了两次"],
      duplicate_charge_a1001: ["页面卡住", "扣了两次"],
      logistics_a9999: ["A9999", "发货通知"],
      checkout_outage: ["美国站和加拿大站", "502", "下不了单"],
    };
    for (const preset of DEMO_QUICK_FILL_PRESETS) {
      for (const keyword of expectedKeywords[preset.id]) {
        assert.ok(
          preset.description.includes(keyword),
          `${preset.id} must keep "${keyword}"`,
        );
      }
    }
  });

  it("fails fast for an unknown preset id", () => {
    assert.throws(
      () => getDemoQuickFillPreset("missing" as DemoQuickFillPresetId),
      /Unknown demo quick-fill preset/,
    );
  });
});
