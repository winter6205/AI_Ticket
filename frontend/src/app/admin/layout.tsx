import type { ReactNode } from "react";
import { DemoFaultDrillBar } from "@/components/DemoFaultDrillBar";

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <DemoFaultDrillBar />
      {children}
    </>
  );
}
