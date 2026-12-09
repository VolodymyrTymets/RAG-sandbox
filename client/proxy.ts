import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { ACCESS_COOKIE } from "./lib/cookie-names.ts";

// An optimistic check: the cookie is only present or not. The real check is the home page asking the API (ADR-116).
export function proxy(request: NextRequest): NextResponse {
  const signedIn = request.cookies.has(ACCESS_COOKIE);
  const { pathname } = request.nextUrl;
  if (pathname === "/" && !signedIn) {
    return NextResponse.redirect(new URL("/sign-in", request.url));
  }
  if (pathname === "/sign-in" && signedIn) {
    return NextResponse.redirect(new URL("/", request.url));
  }
  return NextResponse.next();
}

// /session/expired is left out on purpose: it must run while a bad cookie is still present.
export const config = {
  matcher: ["/", "/sign-in"],
};
