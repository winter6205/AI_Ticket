/**
 * Build a safe same-origin path from an untrusted `next` query parameter.
 * An empty string means the caller should use its own default destination.
 */
export function sanitizeNextPath(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//")) {
    return "";
  }
  // Browsers normalize "\" to "/", so reject it before using the value as a redirect target.
  if (raw.includes("\\") || /[\u0000-\u001f]/.test(raw)) {
    return "";
  }
  return raw;
}
