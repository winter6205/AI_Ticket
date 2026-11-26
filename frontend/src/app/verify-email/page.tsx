"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Link2Off,
  Loader2,
  MailCheck,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useAuthSession } from "@/components/AuthSessionProvider";
import { ApiError, verifyEmailToken } from "@/lib/api";

type VerificationView =
  | { kind: "idle" }
  | { kind: "submitting" }
  | { kind: "verified" }
  | { kind: "already_verified" }
  | { kind: "expired" }
  | { kind: "invalid" }
  | { kind: "failed"; message: string };

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<VerifyCard><LoadingBody text="正在加载验证页面…" /></VerifyCard>}>
      <VerifyEmailContent />
    </Suspense>
  );
}

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const token = (searchParams.get("token") ?? "").trim();
  const { session, isLoading, error, refresh } = useAuthSession();
  const [view, setView] = useState<VerificationView>({ kind: "idle" });

  async function handleConfirm() {
    if (!token || view.kind === "submitting") {
      return;
    }
    setView({ kind: "submitting" });
    try {
      const result = await verifyEmailToken(token);
      setView({ kind: result.status });
    } catch (err) {
      if (err instanceof ApiError && err.status === 410) {
        setView({ kind: "expired" });
      } else if (
        err instanceof ApiError &&
        (err.status === 404 || err.status === 409)
      ) {
        setView({ kind: "invalid" });
      } else if (err instanceof ApiError) {
        setView({ kind: "failed", message: err.detail });
      } else {
        setView({
          kind: "failed",
          message: "网络连接异常，请检查网络后重试。",
        });
      }
    }
  }

  if (isLoading) {
    return (
      <VerifyCard>
        <LoadingBody text="正在加载验证页面…" />
      </VerifyCard>
    );
  }

  if (!session) {
    return (
      <VerifyCard>
        <StateBlock
          tone="error"
          icon={<AlertCircle className="h-5 w-5" strokeWidth={1.8} />}
          title="无法获取验证配置"
          description={error ?? "验证服务暂不可用，请稍后重试。"}
        />
        <Footer onRetry={() => void refresh()} />
      </VerifyCard>
    );
  }

  if (session.auth_mode === "demo") {
    return (
      <VerifyCard>
        <StateBlock
          tone="neutral"
          icon={<ShieldCheck className="h-5 w-5" strokeWidth={1.8} />}
          title="演示模式未启用邮箱验证"
          description="当前部署运行在演示模式，不会发送验证邮件，也无需验证邮箱所有权。企业模式下，验证邮件中的链接会在此页面完成确认。"
        />
        <Footer />
      </VerifyCard>
    );
  }

  if (!token) {
    return (
      <VerifyCard>
        <StateBlock
          tone="error"
          icon={<Link2Off className="h-5 w-5" strokeWidth={1.8} />}
          title="验证链接不完整"
          description="链接缺少验证令牌，请从验证邮件中重新打开完整链接。"
        />
        <Footer />
      </VerifyCard>
    );
  }

  switch (view.kind) {
    case "submitting":
      return (
        <VerifyCard>
          <LoadingBody text="正在验证邮箱所有权…" />
        </VerifyCard>
      );
    case "verified":
      return (
        <VerifyCard>
          <StateBlock
            tone="success"
            icon={<CheckCircle2 className="h-5 w-5" strokeWidth={1.8} />}
            title="邮箱验证成功"
            description="该邮箱已绑定到对应工单。客服重新分析该工单时，即可读取该邮箱名下的订单与支付事实。"
          />
          <Footer />
        </VerifyCard>
      );
    case "already_verified":
      return (
        <VerifyCard>
          <StateBlock
            tone="success"
            icon={<CheckCircle2 className="h-5 w-5" strokeWidth={1.8} />}
            title="该邮箱已完成验证"
            description="此验证链接此前已确认，无需重复操作。"
          />
          <Footer />
        </VerifyCard>
      );
    case "expired":
      return (
        <VerifyCard>
          <StateBlock
            tone="error"
            icon={<Clock className="h-5 w-5" strokeWidth={1.8} />}
            title="验证链接已过期"
            description="请回到工单回执，使用「重发验证邮件」获取新的链接；重发后旧链接立即失效。"
          />
          <Footer />
        </VerifyCard>
      );
    case "invalid":
      return (
        <VerifyCard>
          <StateBlock
            tone="error"
            icon={<Link2Off className="h-5 w-5" strokeWidth={1.8} />}
            title="验证链接无效"
            description="链接可能不完整、已失效或与工单不匹配。请使用工单回执重新发送验证邮件。"
          />
          <Footer />
        </VerifyCard>
      );
    case "failed":
      return (
        <VerifyCard>
          <StateBlock
            tone="error"
            icon={<AlertCircle className="h-5 w-5" strokeWidth={1.8} />}
            title="验证未能完成"
            description={view.message}
          />
          <Footer onRetry={handleConfirm} />
        </VerifyCard>
      );
    case "idle":
      return (
        <VerifyCard>
          <div className="flex items-start gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]">
              <MailCheck className="h-5 w-5" strokeWidth={1.8} />
            </span>
            <div>
              <h2 className="text-lg font-semibold text-ink-primary">
                确认验证联系邮箱
              </h2>
              <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
                确认后，该邮箱将绑定到对应工单，作为客服核查订单与支付信息的邮箱所有权凭证。此操作不会触发新的分析。
              </p>
            </div>
          </div>
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-5">
            <Link
              href="/"
              className="text-sm text-ink-secondary transition-colors hover:text-ink-primary"
            >
              返回客户服务中心
            </Link>
            <button type="button" onClick={handleConfirm} className="btn-primary">
              <ShieldCheck className="h-4 w-4" />
              <span>确认验证邮箱</span>
            </button>
          </div>
        </VerifyCard>
      );
  }
}

function VerifyCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-lg space-y-6">
      <section className="space-y-2 text-center sm:text-left">
        <p className="text-xs font-medium uppercase tracking-[0.16em] text-celadon">
          Email Verification
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-ink-primary">
          验证联系邮箱
        </h1>
      </section>
      <div className="editorial-card p-6 sm:p-8">{children}</div>
    </div>
  );
}

const TONE_STYLES = {
  success: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
  error: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
  neutral: "border-hairline bg-stonewash text-ink-secondary",
} as const;

function StateBlock({
  tone,
  icon,
  title,
  description,
}: {
  tone: keyof typeof TONE_STYLES;
  icon: React.ReactNode;
  title: string;
  description: string;
}) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className="flex items-start gap-3"
    >
      <span
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full border ${TONE_STYLES[tone]}`}
      >
        {icon}
      </span>
      <div>
        <h2 className="text-lg font-semibold text-ink-primary">{title}</h2>
        <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
          {description}
        </p>
      </div>
    </div>
  );
}

function Footer({ onRetry }: { onRetry?: () => void }) {
  return (
    <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-5">
      <Link
        href="/"
        className="text-sm text-ink-secondary transition-colors hover:text-ink-primary"
      >
        返回客户服务中心
      </Link>
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn-secondary">
          <RefreshCw className="h-4 w-4" />
          <span>重试</span>
        </button>
      )}
    </div>
  );
}

function LoadingBody({ text }: { text: string }) {
  return (
    <div className="flex items-center justify-center gap-2.5 py-16 text-sm text-ink-secondary">
      <Loader2 className="h-4 w-4 animate-spin text-celadon" />
      <span>{text}</span>
    </div>
  );
}
