"use client";

import { useState } from "react";
import { FilePlus2, SearchCheck } from "lucide-react";
import { CustomerLookupForm } from "@/components/CustomerLookupForm";
import { CustomerSubmitForm } from "@/components/CustomerSubmitForm";

type PortalTab = "submit" | "lookup";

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
    <div className="mx-auto max-w-3xl space-y-8">
      <section className="space-y-2 text-center sm:text-left">
        <p className="text-xs font-medium uppercase tracking-[0.16em] text-celadon">
          Customer Service Portal
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-ink-primary sm:text-3xl">
          客户服务中心
        </h1>
        <p className="text-sm leading-relaxed text-ink-secondary">
          免登录提交问题或凭工单编号与邮箱查询最新进展与处理回复。
        </p>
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
