// Kept apart from session.ts, which is server-only and reads next/headers; the proxy needs the names and options too.
export const ACCESS_COOKIE = "rag_access";
export const REFRESH_COOKIE = "rag_refresh";

// These mirror the API defaults JWT_ACCESS_TOKEN_EXPIRES_IN (15m) and JWT_REFRESH_TOKEN_EXPIRES_IN (7d); the API does not send an
// expiry, so a change there needs a change here (ADR-116). The access cookie ends a minute early, so it is renewed before the
// API starts refusing the token in it (ADR-126).
export const ACCESS_MAX_AGE_SECONDS = 14 * 60;
export const REFRESH_MAX_AGE_SECONDS = 7 * 24 * 60 * 60;

export type SessionCookieOptions = {
  readonly httpOnly: true;
  readonly sameSite: "lax";
  readonly secure: boolean;
  readonly path: "/";
  readonly maxAge: number;
};

export function cookieOptions(maxAge: number): SessionCookieOptions {
  return {
    httpOnly: true,
    sameSite: "lax",
    // Plain http on localhost in development; a production build is served over https.
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
  };
}
