"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import {
  Feather,
  LayoutGrid,
  Loader2,
  LogIn,
  LogOut,
  MessageSquareText,
} from "lucide-react";
import { useAuthSession } from "./AuthSessionProvider";

export function TopNav() {
  const pathname = usePathname();
  const router = useRouter();
  const { session, logout } = useAuthSession();
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutFailed, setLogoutFailed] = useState(false);
  const isAdmin = pathname.startsWith("/admin");
  const isEnterprise = session?.auth_mode === "enterprise";

  async function handleLogout() {
    if (isLoggingOut) {
      return;
    }
    setIsLoggingOut(true);
    setLogoutFailed(false);
    try {
      await logout();
      if (isAdmin) {
        router.replace("/login");
      }
    } catch {
      // EXIT: Logout request failure keeps the current session visible; the operator may retry.
      setLogoutFailed(true);
    } finally {
      setIsLoggingOut(false);
    }
  }

  return (
    <header className="sticky top-0 z-30 border-b border-hairline bg-porcelain/90 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
        <Link
          href="/"
          className="group flex items-center gap-2.5 text-ink-primary transition-opacity hover:opacity-85"
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-hairline bg-celadon-wash text-celadon">
            <Feather className="h-4 w-4" strokeWidth={1.8} />
          </span>
          <div className="flex items-baseline gap-2">
            <span className="text-base font-semibold tracking-tight text-ink-primary">
              AI Ticket
            </span>
            <span className="hidden text-xs text-ink-muted sm:inline">
              · 智能工单
            </span>
          </div>
        </Link>

        <div className="flex items-center gap-2.5">
          <nav
            aria-label="主导航"
            className="flex items-center gap-1.5 rounded-xl border border-hairline bg-stonewash/70 p-1"
          >
            <Link
              href="/"
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium transition-colors ${
                !isAdmin
                  ? "bg-white text-celadon shadow-card"
                  : "text-ink-secondary hover:text-ink-primary"
              }`}
            >
              <MessageSquareText className="h-3.5 w-3.5" strokeWidth={1.8} />
              <span>客户服务</span>
            </Link>
            <Link
              href="/admin"
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium transition-colors ${
                isAdmin
                  ? "bg-white text-celadon shadow-card"
                  : "text-ink-secondary hover:text-ink-primary"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" strokeWidth={1.8} />
              <span>管理后台</span>
            </Link>
          </nav>

          {isEnterprise &&
            (session?.authenticated ? (
              <div className="flex items-center gap-2 border-l border-hairline pl-3">
                <div className="hidden max-w-[160px] text-right sm:block">
                  <div className="truncate text-xs font-medium text-ink-primary">
                    {session.display_name || session.email || "员工账号"}
                  </div>
                  {session.display_name && session.email && (
                    <div className="truncate text-[11px] text-ink-muted">
                      {session.email}
                    </div>
                  )}
                </div>
                {logoutFailed && (
                  <span role="status" className="text-[11px] text-[#9B3B33]">
                    退出失败
                  </span>
                )}
                <button
                  type="button"
                  onClick={handleLogout}
                  disabled={isLoggingOut}
                  className="btn-secondary px-2.5 py-1.5 text-xs"
                >
                  {isLoggingOut ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <LogOut className="h-3.5 w-3.5" />
                  )}
                  <span>退出</span>
                </button>
              </div>
            ) : (
              <Link
                href="/login"
                className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:bg-stonewash hover:text-ink-primary"
              >
                <LogIn className="h-3.5 w-3.5" />
                <span>员工登录</span>
              </Link>
            ))}
        </div>
      </div>
    </header>
  );
}
