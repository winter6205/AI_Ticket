export const dynamic = "force-dynamic";

const FORWARDED_HEADERS = ["cookie", "origin", "referer", "accept"] as const;

function isValidTicketNo(ticketNo: string): boolean {
  const trimmed = ticketNo.trim();
  if (!trimmed || trimmed === "." || trimmed === "..") {
    return false;
  }
  return !trimmed.includes("/") && !trimmed.includes("\\");
}

function resolveBackendBaseUrl(): string {
  const configured = process.env.BACKEND_INTERNAL_URL || "http://backend:8000";
  return configured.replace(/\/+$/, "");
}

/**
 * Dedicated streaming Route Handler bypassing Next.js global compression for live SSE frames.
 */
export async function POST(
  request: Request,
  context: { params: Promise<{ ticket_no: string }> },
): Promise<Response> {
  const { ticket_no: rawTicketNo } = await context.params;
  const ticketNo = rawTicketNo.trim();
  if (!isValidTicketNo(ticketNo)) {
    return Response.json({ detail: "Invalid ticket number" }, { status: 400 });
  }

  const target = resolveBackendBaseUrl();
  const upstreamUrl = `${target}/api/admin/tickets/${encodeURIComponent(ticketNo)}/reanalyze/stream`;

  const headers = new Headers();
  for (const name of FORWARDED_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) {
      headers.set(name, value);
    }
  }
  if (!headers.has("accept")) {
    headers.set("accept", "text/event-stream");
  }

  let upstream: Response;
  try {
    upstream = await fetch(upstreamUrl, {
      method: "POST",
      headers,
      cache: "no-store",
      signal: request.signal,
    });
  } catch {
    // EXIT: Upstream SSE stream unreachable or aborted before response headers; map to 502.
    return Response.json(
      { detail: "Upstream stream unavailable" },
      { status: 502 },
    );
  }

  if (upstream.status !== 200) {
    const errorHeaders = new Headers();
    const contentType = upstream.headers.get("content-type");
    if (contentType) {
      errorHeaders.set("Content-Type", contentType);
    }
    const body = await upstream.arrayBuffer();
    return new Response(body, {
      status: upstream.status,
      headers: errorHeaders,
    });
  }

  if (!upstream.body) {
    // EXIT: Upstream returned HTTP 200 without a readable stream body.
    return Response.json(
      { detail: "Upstream stream unavailable" },
      { status: 502 },
    );
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
