"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import {
  AlertCircle,
  ArrowLeft,
  LayoutGrid,
  Loader2,
  LogIn,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useAuthSession } from "@/components/AuthSessionProvider";
import { sanitizeNextPath } from "@/lib/navigation";

export default function LoginPage() {
  return (
    <Suspense fallback={<LoginCard><LoadingBody /></LoginCard>}>
      <LoginContent />
    </Suspense>
  );
}

function LoginContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { session, isLoading, error, refresh } = useAuthSession();

  const requestedNext = sanitizeNextPath(searchParams.get("next"));
  // Avoid a redirect loop when a crafted link points the destination back at the login page.
  const nextPath = requestedNext.startsWith("/login") ? "" : requestedNext;
  const signInFailed = searchParams.get("error") === "signin_failed";

  useEffect(() => {
    if (!session?.authenticated) {
      return;
    }
    const target =
      session.role === "operator" ? nextPath || "/admin" : nextPath || "/";
    router.replace(target);
  }, [session, nextPath, router]);

  if (isLoading || session?.authenticated) {
    return (
      <LoginCard>
        <LoadingBody />
      </LoginCard>
    );
  }

  if (!session) {
    return (
      <LoginCard>
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]">
            <AlertCircle className="h-5 w-5" strokeWidth={1.8} />
          </span>
          <div>
            <h2 className="text-lg font-semibold text-ink-primary">
              无法获取登录状态
            </h2>
            <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
              {error ?? "登录服务暂不可用，请稍后重试。"}
            </p>
          </div>
        </div>
        <div className="mt-6 flex flex-wrap items-center justify-end gap-3 border-t border-hairline pt-5">
          <Link href="/" className="btn-secondary">
            返回客户服务中心
          </Link>
          <button type="button" onClick={() => void refresh()} className="btn-primary">
            <RefreshCw className="h-4 w-4" />
            <span>重试</span>
          </button>
        </div>
      </LoginCard>
    );
  }

  if (session.auth_mode === "demo") {
    return (
      <LoginCard>
        <div className="flex items-start gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-hairline bg-stonewash text-ink-secondary">
            <ShieldCheck className="h-5 w-5" strokeWidth={1.8} />
          </span>
          <div>
            <h2 className="text-lg font-semibold text-ink-primary">演示模式</h2>
            <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
              当前部署运行在演示模式，未启用员工统一身份登录。管理后台在演示模式中匿名开放，无需登录。
            </p>
          </div>
        </div>
        <div className="mt-6 flex flex-wrap items-center justify-end gap-3 border-t border-hairline pt-5">
          <Link href="/" className="btn-secondary">
            返回客户服务中心
          </Link>
          <Link href={nextPath || "/admin"} className="btn-primary">
            <LayoutGrid className="h-4 w-4" />
            <span>进入管理后台</span>
          </Link>
        </div>
      </LoginCard>
    );
  }

  const signInHref = nextPath
    ? `/api/auth/login?return_to=${encodeURIComponent(nextPath)}`
    : "/api/auth/login";

  return (
    <LoginCard>
      <div className="flex items-start gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]">
          <ShieldCheck className="h-5 w-5" strokeWidth={1.8} />
        </span>
        <div>
          <h2 className="text-lg font-semibold text-ink-primary">员工登录</h2>
          <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
            使用企业统一身份登录，处理共享工单队列。客户提交与查询无需登录。
          </p>
        </div>
      </div>

      {signInFailed && (
        <div
          role="alert"
          className="mt-5 flex items-start gap-2.5 rounded-xl border border-[#EED0CB] bg-[#FBF0EE] px-4 py-3 text-sm text-[#9B3B33]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            登录未完成。可能是登录已取消、状态已过期或身份信息未通过校验，请重新登录。
          </span>
        </div>
      )}

      <div className="mt-6 rounded-xl border border-hairline bg-stonewash/50 px-4 py-3 text-xs leading-relaxed text-ink-secondary">
        仅员工组账号可进入管理后台；其他账号登录后没有管理权限，仍可返回客户服务中心。
      </div>

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-5">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm text-ink-secondary transition-colors hover:text-ink-primary"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>返回客户服务中心</span>
        </Link>
        <a href={signInHref} className="btn-primary">
          <LogIn className="h-4 w-4" />
          <span>使用企业账号登录</span>
        </a>
      </div>
    </LoginCard>
  );
}

function LoginCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-lg space-y-6">
      <section className="space-y-2 text-center sm:text-left">
        <p className="text-xs font-medium uppercase tracking-[0.16em] text-celadon">
          Staff Sign-In
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-ink-primary">
          员工身份验证
        </h1>
      </section>
      <div className="editorial-card p-6 sm:p-8">{children}</div>
    </div>
  );
}

function LoadingBody() {
  return (
    <div className="flex items-center justify-center gap-2.5 py-16 text-sm text-ink-secondary">
      <Loader2 className="h-4 w-4 animate-spin text-celadon" />
      <span>正在确认登录状态…</span>
    </div>
  );
}
