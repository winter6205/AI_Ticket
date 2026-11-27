// Enterprise-only gate for admin pages. Demo passes through; the backend still enforces
// every admin API, so this is an entry-point check rather than the authorization boundary.

import { NextResponse, type NextRequest } from "next/server";

const DEFAULT_SESSION_COOKIE = "ai_ticket_session";

export function middleware(request: NextRequest): NextResponse {
  if (process.env.AUTH_MODE !== "enterprise") {
    return NextResponse.next();
  }

  if (request.nextUrl.pathname === "/admin/compare") {
    return new NextResponse(null, { status: 404 });
  }

  const cookieName =
    process.env.SESSION_COOKIE_NAME || DEFAULT_SESSION_COOKIE;
  if (request.cookies.has(cookieName)) {
    return NextResponse.next();
  }

  const loginUrl = new URL("/login", request.url);
  loginUrl.searchParams.set(
    "next",
    `${request.nextUrl.pathname}${request.nextUrl.search}`,
  );
  return NextResponse.redirect(loginUrl);
}

export const config = {
  matcher: ["/admin", "/admin/:path*"],
};
