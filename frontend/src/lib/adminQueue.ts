import type { AdminTicketListItem } from "./types.ts";

export type AdminQueueTab = "all" | "urgent" | "attention";

/**
 * Returns true when a ticket has failed AI analysis or an unconfirmed/failed alert.
 */
export function needsOperatorAttention(
  item: Pick<AdminTicketListItem, "analysis_status" | "notification_status">,
): boolean {
  return (
    item.analysis_status === "FAILED" ||
    item.notification_status === "FAILED" ||
    item.notification_status === "UNKNOWN"
  );
}

/**
 * Filters ticket list items according to the active operator queue tab.
 */
export function filterItemsByQueue(
  items: AdminTicketListItem[],
  queue: AdminQueueTab,
): AdminTicketListItem[] {
  if (queue === "urgent") {
    return items.filter((item) => item.ai_priority === "高");
  }
  if (queue === "attention") {
    return items.filter((item) => needsOperatorAttention(item));
  }
  return items;
}

/**
 * Counts tickets requiring operator intervention in the provided list.
 */
export function countAttentionItems(items: AdminTicketListItem[]): number {
  return items.reduce(
    (count, item) => (needsOperatorAttention(item) ? count + 1 : count),
    0,
  );
}
