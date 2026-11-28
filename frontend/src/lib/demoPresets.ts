/**
 * Demo-only quick-fill presets shared by the customer intake form and the
 * admin empty-queue sample runner so both entry points submit identical cases.
 */

export type DemoScenarioKey = "order_payment" | "technical" | "general";

const DEMO_QUICK_FILL_PRESET_DEFINITIONS = [
  {
    id: "bulk_purchase",
    label: "批量采购咨询",
    scenario: "general",
    customerName: "陈思远",
    customerEmail: "siyuan.chen@example.test",
    orderId: "",
    description:
      "我们在加拿大开店，想先订 50 件试卖。这个数量能走批发价吗？有最低起订量吗？",
  },
  {
    id: "duplicate_charge_a1002",
    label: "疑似重复扣款 · A1002",
    scenario: "order_payment",
    customerName: "李佳怡",
    customerEmail: "jiayi.li@example.test",
    orderId: "A1002",
    description:
      "我只下了一单，信用卡账单上却出现了两笔金额一样的扣款。能帮我查一下是不是扣了两次吗？",
  },
  {
    id: "duplicate_charge_a1001",
    label: "疑似重复扣款 · A1001",
    scenario: "order_payment",
    customerName: "王浩然",
    customerEmail: "haoran.wang@example.test",
    orderId: "A1001",
    description:
      "结账时页面卡住了，我又点了一次付款。现在担心同一单扣了两次，能帮我核对一下吗？",
  },
  {
    id: "logistics_a9999",
    label: "物流查询 · A9999",
    scenario: "order_payment",
    customerName: "赵敏",
    customerEmail: "min.zhao@example.test",
    orderId: "",
    description:
      "确认邮件里的订单号是 A9999，我还没收到发货通知，能帮我查一下吗？",
  },
  {
    id: "checkout_outage",
    label: "多站点结账故障",
    scenario: "technical",
    customerName: "孙立群",
    customerEmail: "liqun.sun@example.test",
    orderId: "",
    description:
      "我们是店铺运营。今天美国站和加拿大站都有买家反馈结账报 502，我们用电脑和手机都复现了，两个站点的买家现在都下不了单。",
  },
] as const;

export type DemoQuickFillPresetId =
  (typeof DEMO_QUICK_FILL_PRESET_DEFINITIONS)[number]["id"];

export interface DemoQuickFillPreset {
  id: DemoQuickFillPresetId;
  label: string;
  scenario: DemoScenarioKey;
  customerName: string;
  customerEmail: string;
  orderId: string;
  description: string;
}

export const DEMO_QUICK_FILL_PRESETS: readonly DemoQuickFillPreset[] =
  DEMO_QUICK_FILL_PRESET_DEFINITIONS;

/** Return one preset by id; a missing id is a configuration defect, not a fallback. */
export function getDemoQuickFillPreset(
  id: DemoQuickFillPresetId,
): DemoQuickFillPreset {
  const preset = DEMO_QUICK_FILL_PRESETS.find((candidate) => candidate.id === id);
  if (!preset) {
    throw new Error(`Unknown demo quick-fill preset: ${id}`);
  }
  return preset;
}
