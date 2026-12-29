import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { apiFetch } from "@/lib/api";
import type { TokenPair } from "@/lib/auth-response";
import { isOwnOrigin } from "@/lib/chat-request";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE_SECONDS,
  cookieOptions,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE_SECONDS,
} from "@/lib/cookie-names";
import { createRefresher } from "@/lib/refresh";

// An API that accepts the connection and never answers must not hold every page of the session with it.
const REFRESH_TIMEOUT_MS = 10_000;

// The one place the session is renewed, so no page, action or route has to (ADR-126).
const refresh = createRefresher(async (refreshToken) => {
  const response = await apiFetch("/auth/refresh", {
    method: "POST",
    headers: { "x-refresh-token": refreshToken },
    signal: AbortSignal.timeout(REFRESH_TIMEOUT_MS),
  });
  const body: unknown = await response.json().catch(() => null);
  return { status: response.status, body };
});

// An optimistic check: the cookie is only present or not. The real check is the page asking the API (ADR-116).
function route(request: NextRequest, forwardCookies: boolean): NextResponse {
  const signedIn = request.cookies.has(ACCESS_COOKIE);
  const { pathname } = request.nextUrl;
  if ((pathname === "/" || pathname === "/memories" || pathname === "/upload") && !signedIn && request.method === "GET") {
    return NextResponse.redirect(new URL("/sign-in", request.url));
  }
  if (pathname === "/sign-in" && signedIn) {
    return NextResponse.redirect(new URL("/", request.url));
  }
  // The headers are passed on only when the cookies in them were changed here.
  return forwardCookies ? NextResponse.next({ request: { headers: request.headers } }) : NextResponse.next();
}

function renewed(request: NextRequest, tokens: TokenPair): NextResponse {
  request.cookies.set(ACCESS_COOKIE, tokens.accessToken);
  request.cookies.set(REFRESH_COOKIE, tokens.refreshToken);
  const response = route(request, true);
  response.cookies.set(ACCESS_COOKIE, tokens.accessToken, cookieOptions(ACCESS_MAX_AGE_SECONDS));
  response.cookies.set(REFRESH_COOKIE, tokens.refreshToken, cookieOptions(REFRESH_MAX_AGE_SECONDS));
  return response;
}

export async function proxy(request: NextRequest): Promise<NextResponse> {
  const { pathname } = request.nextUrl;
  const isApi = pathname.startsWith("/api/");
  // Before anything is renewed: a page of another origin must not be able to spend the single-use refresh token.
  if (isApi && !isOwnOrigin(request.headers.get("origin"), request.headers.get("host"))) {
    return new NextResponse(null, { status: 403 });
  }
  const refreshToken = request.cookies.get(REFRESH_COOKIE)?.value;
  // A sign-in being submitted replaces the session, so the old one is left alone.
  const signingIn = pathname === "/sign-in" && request.method !== "GET";
  if (request.cookies.has(ACCESS_COOKIE) || refreshToken === undefined || refreshToken === "" || signingIn) {
    // The stream route answers 401 by itself.
    return isApi ? NextResponse.next() : route(request, false);
  }

  const outcome = await refresh(refreshToken);
  switch (outcome.kind) {
    case "refreshed":
      return renewed(request, outcome.tokens);
    case "rejected": {
      request.cookies.delete(REFRESH_COOKIE);
      const response = isApi ? new NextResponse(null, { status: 401 }) : route(request, true);
      response.cookies.delete(ACCESS_COOKIE);
      response.cookies.delete(REFRESH_COOKIE);
      return response;
    }
    case "unavailable":
      // The cookies are kept: the API may be back for the next request.
      return isApi ? new NextResponse(null, { status: 503 }) : NextResponse.next();
    default: {
      const unreachable: never = outcome;
      throw new Error(`Unknown refresh outcome: ${JSON.stringify(unreachable)}`);
    }
  }
}

// /session/expired is left out on purpose: it must run while a bad cookie is still present.
export const config = {
  matcher: ["/", "/memories", "/upload", "/sign-in", "/api/chat/:path*"],
};
