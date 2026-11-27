"use client";

import { useState } from "react";
import { CheckCircle2, FilePlus2, GitFork, SearchCheck } from "lucide-react";
import { CustomerLookupForm } from "@/components/CustomerLookupForm";
import { CustomerSubmitForm } from "@/components/CustomerSubmitForm";

type PortalTab = "submit" | "lookup";

const SERVICE_STEPS = [
  {
    step: "1",
    title: "提交问题",
    detail: "选择问题类型并填写描述，如有相关订单可一并填写单号。",
    Icon: FilePlus2,
  },
  {
    step: "2",
    title: "智能分流与核查",
    detail: "系统自动识别问题并核查订单状态，快速分派至对应处理团队。",
    Icon: GitFork,
  },
  {
    step: "3",
    title: "查看进度与回复",
    detail: "凭工单编号与联系邮箱随时追踪处理阶段及官方回复。",
    Icon: CheckCircle2,
  },
] as const;

export default function CustomerPortalPage() {
  const [activeTab, setActiveTab] = useState<PortalTab>("submit");
  const [prefillTicketNo, setPrefillTicketNo] = useState("");
  const [prefillEmail, setPrefillEmail] = useState("");

  function handleGoToLookup(ticketNo: string, email: string) {
    setPrefillTicketNo(ticketNo);
    setPrefillEmail(email);
    setActiveTab("lookup");
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <section className="space-y-2 text-center sm:text-left">
        <p className="text-xs font-medium uppercase tracking-[0.16em] text-celadon">
          Customer Service Portal
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-ink-primary sm:text-3xl">
          客户服务中心
        </h1>
        <p className="text-sm leading-relaxed text-ink-secondary">
          免登录提交问题，或凭工单编号与邮箱随时查看处理进度与官方回复。
        </p>
      </section>

      <section aria-label="服务流程说明" className="editorial-card bg-porcelain/70 p-4 sm:p-5">
        <ol className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-4">
          {SERVICE_STEPS.map(({ step, title, detail, Icon }) => (
            <li
              key={step}
              className="flex items-start gap-3 rounded-lg border border-hairline/80 bg-white px-3.5 py-3"
            >
              <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-celadon-wash text-xs font-semibold text-celadon">
                {step}
              </span>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-sm font-medium text-ink-primary">
                  <Icon className="h-3.5 w-3.5 shrink-0 text-celadon" strokeWidth={1.8} />
                  <span>{title}</span>
                </div>
                <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                  {detail}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <div
        role="tablist"
        aria-label="客户服务功能切换"
        className="inline-flex w-full rounded-xl border border-hairline bg-stonewash/80 p-1 sm:w-auto"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "submit"}
          onClick={() => setActiveTab("submit")}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg px-5 py-2.5 text-sm font-medium transition-all sm:flex-initial ${
            activeTab === "submit"
              ? "bg-white text-celadon shadow-card"
              : "text-ink-secondary hover:text-ink-primary"
          }`}
        >
          <FilePlus2 className="h-4 w-4" strokeWidth={1.8} />
          <span>提交新工单</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "lookup"}
          onClick={() => setActiveTab("lookup")}
          className={`flex flex-1 items-center justify-center gap-2 rounded-lg px-5 py-2.5 text-sm font-medium transition-all sm:flex-initial ${
            activeTab === "lookup"
              ? "bg-white text-celadon shadow-card"
              : "text-ink-secondary hover:text-ink-primary"
          }`}
        >
          <SearchCheck className="h-4 w-4" strokeWidth={1.8} />
          <span>查询工单进度</span>
        </button>
      </div>

      {activeTab === "submit" ? (
        <CustomerSubmitForm onGoToLookup={handleGoToLookup} />
      ) : (
        <CustomerLookupForm
          initialTicketNo={prefillTicketNo}
          initialEmail={prefillEmail}
        />
      )}
    </div>
  );
}
