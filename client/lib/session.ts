// The session is two httpOnly cookies set by Server Actions (ADR-116). Browser JavaScript never sees a token.
import "server-only";

import { cookies } from "next/headers";

import type { TokenPair } from "@/lib/auth-response";

import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE_SECONDS,
  cookieOptions,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE_SECONDS,
} from "@/lib/cookie-names";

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

export async function hasRefreshToken(): Promise<boolean> {
  const value = (await cookies()).get(REFRESH_COOKIE)?.value;
  return value !== undefined && value !== "";
}
