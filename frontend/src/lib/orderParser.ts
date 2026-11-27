const BODY_ORDER_PATTERN = /(?<![A-Za-z0-9])[Aa]\d{4}(?![A-Za-z0-9])/g;

/**
 * Extract normalized order ID candidates matching backend rules:
 * non-empty trimmed orderId first, then A#### body matches in encounter order.
 */
export function extractOrderCandidates(
  orderId: string | null | undefined,
  description: string | null | undefined,
): string[] {
  const seen = new Set<string>();
  const candidates: string[] = [];

  const addCandidate = (raw: string) => {
    const normalized = raw.trim().toUpperCase();
    if (normalized.length === 0 || seen.has(normalized)) {
      return;
    }
    seen.add(normalized);
    candidates.push(normalized);
  };

  if (typeof orderId === "string") {
    addCandidate(orderId);
  }

  if (typeof description === "string" && description.length > 0) {
    const matches = description.matchAll(BODY_ORDER_PATTERN);
    for (const match of matches) {
      addCandidate(match[0]);
    }
  }

  return candidates;
}

/**
 * Format customer-facing order reference from explicit order_id or a unique body match.
 */
export function formatPublicOrderDisplay(
  orderId: string | null | undefined,
  description: string | null | undefined,
): string {
  const trimmedOrderId = typeof orderId === "string" ? orderId.trim() : "";
  if (trimmedOrderId.length > 0) {
    return trimmedOrderId;
  }
  const candidates = extractOrderCandidates(null, description);
  return candidates.length === 1 ? `已从描述识别 ${candidates[0]}` : "未填写";
}
