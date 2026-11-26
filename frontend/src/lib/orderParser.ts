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
