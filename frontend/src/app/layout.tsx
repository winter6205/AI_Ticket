import type { Metadata } from "next";
import "./globals.css";
import { AuthSessionProvider } from "@/components/AuthSessionProvider";
import { TopNav } from "@/components/TopNav";

export const metadata: Metadata = {
  title: "AI Ticket · 智能工单系统",
  description: "企业智能工单提交、进度追踪与管理处置工作台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen bg-porcelain font-sans text-ink-primary antialiased">
        <AuthSessionProvider>
          <TopNav />
          <main className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
            {children}
          </main>
        </AuthSessionProvider>
      </body>
    </html>
  );
}
