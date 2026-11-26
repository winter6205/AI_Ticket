"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Feather, LayoutGrid, MessageSquareText } from "lucide-react";

export function TopNav() {
  const pathname = usePathname();
  const isAdmin = pathname.startsWith("/admin");

  return (
    <header className="sticky top-0 z-30 border-b border-hairline bg-porcelain/90 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6 lg:px-8">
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
      </div>
    </header>
  );
}
