// The session is two httpOnly cookies set by Server Actions (ADR-116). Browser JavaScript never sees a token.
import "server-only";

import { cookies } from "next/headers";

import type { TokenPair } from "./auth-response.ts";

export const ACCESS_COOKIE = "rag_access";
export const REFRESH_COOKIE = "rag_refresh";

// These mirror the API defaults JWT_ACCESS_TOKEN_EXPIRES_IN (15m) and JWT_REFRESH_TOKEN_EXPIRES_IN (7d); the API does not send an
// expiry, so a change there needs a change here (ADR-116).
const ACCESS_MAX_AGE_SECONDS = 15 * 60;
const REFRESH_MAX_AGE_SECONDS = 7 * 24 * 60 * 60;

function cookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    sameSite: "lax",
    // Plain http on localhost in development; a production build is served over https.
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
  } as const;
}

// Only in a Server Function or a Route Handler: a render cannot set cookies.
export async function setSession(tokens: TokenPair): Promise<void> {
  const store = await cookies();
  store.set(ACCESS_COOKIE, tokens.accessToken, cookieOptions(ACCESS_MAX_AGE_SECONDS));
  store.set(REFRESH_COOKIE, tokens.refreshToken, cookieOptions(REFRESH_MAX_AGE_SECONDS));
}

export async function clearSession(): Promise<void> {
  const store = await cookies();
  store.delete(ACCESS_COOKIE);
  store.delete(REFRESH_COOKIE);
}

export async function getAccessToken(): Promise<string | null> {
  const value = (await cookies()).get(ACCESS_COOKIE)?.value;
  return value === undefined || value === "" ? null : value;
}
