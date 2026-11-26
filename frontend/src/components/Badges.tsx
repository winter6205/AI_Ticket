import type {
  AnalysisStatus,
  NotificationStatus,
  TicketPriority,
  TicketStatus,
} from "@/lib/types";

const BASE_BADGE =
  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap";

export function PriorityBadge({
  priority,
}: {
  priority: TicketPriority | string | null | undefined;
}) {
  if (!priority) {
    return (
      <span className={`${BASE_BADGE} border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]`}>
        未定级
      </span>
    );
  }

  const styles: Record<string, string> = {
    高: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    中: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    低: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
  };

  return (
    <span
      className={`${BASE_BADGE} ${
        styles[priority] ?? "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]"
      }`}
    >
      优先级 · {priority}
    </span>
  );
}

export function StatusBadge({
  status,
}: {
  status: TicketStatus | string | null | undefined;
}) {
  const styles: Record<string, string> = {
    待处理: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    处理中: "border-[#D4DFEC] bg-[#EEF2F7] text-[#4A6282]",
    已解决: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
  };

  return (
    <span
      className={`${BASE_BADGE} ${
        (status && styles[status]) || "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]"
      }`}
    >
      {status ?? "—"}
    </span>
  );
}

export function NotificationBadge({
  status,
}: {
  status: NotificationStatus | string | null | undefined;
}) {
  const map: Record<string, { label: string; style: string }> = {
    SENT: {
      label: "已送达 SENT",
      style: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
    },
    FAILED: {
      label: "失败 FAILED",
      style: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    },
    UNKNOWN: {
      label: "未知 UNKNOWN",
      style: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    },
    SENDING: {
      label: "发送中 SENDING",
      style: "border-[#D4DFEC] bg-[#EEF2F7] text-[#4A6282]",
    },
    NONE: {
      label: "未触发 NONE",
      style: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
    },
  };

  const resolved = (status && map[status]) || {
    label: status ?? "NONE",
    style: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
  };

  return <span className={`${BASE_BADGE} ${resolved.style}`}>{resolved.label}</span>;
}

export function AnalysisBadge({
  status,
}: {
  status: AnalysisStatus | string | null | undefined;
}) {
  const map: Record<string, { label: string; style: string }> = {
    SUCCEEDED: {
      label: "分析完成",
      style: "border-[#CBE0D5] bg-[#EDF4F0] text-[#3B6757]",
    },
    FAILED: {
      label: "分析失败",
      style: "border-[#EED0CB] bg-[#FBF0EE] text-[#9B3B33]",
    },
    RUNNING: {
      label: "分析中",
      style: "border-[#D4DFEC] bg-[#EEF2F7] text-[#4A6282]",
    },
    PENDING: {
      label: "待分析",
      style: "border-[#EADAB7] bg-[#FAF4E6] text-[#8B641E]",
    },
  };

  const resolved = (status && map[status]) || {
    label: status ?? "—",
    style: "border-[#E2DFD7] bg-[#F4F3EF] text-[#6F787E]",
  };

  return <span className={`${BASE_BADGE} ${resolved.style}`}>{resolved.label}</span>;
}
