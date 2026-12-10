// Renewing the session with the refresh token (RAG-4.6, ADR-126). No Next.js imports, so `node --test` can run it.
import { parseTokenResponse, type TokenPair } from "./auth-response.ts";

export type RefreshOutcome =
  | { readonly kind: "refreshed"; readonly tokens: TokenPair }
  // The API refused the token: the session is over.
  | { readonly kind: "rejected" }
  // The API could not say: keep the cookies and try again later.
  | { readonly kind: "unavailable" };

export type RefreshReply = { readonly status: number; readonly body: unknown };
export type CallRefresh = (refreshToken: string) => Promise<RefreshReply>;

// How long a new pair is handed to requests that still carry the old token: they left the browser before it had the new cookies.
export const REUSE_MS = 10_000;

type Entry = { readonly outcome: Promise<RefreshOutcome>; expiresAt: number | null };

async function callOnce(callApi: CallRefresh, refreshToken: string): Promise<RefreshOutcome> {
  let reply: RefreshReply;
  try {
    reply = await callApi(refreshToken);
  } catch (error: unknown) {
    // The class only: the request held the refresh token (rule D8).
    console.error("Session refresh failed", error instanceof Error ? error.name : typeof error);
    return { kind: "unavailable" };
  }
  if (reply.status === 401) {
    return { kind: "rejected" };
  }
  const tokens = reply.status === 200 ? parseTokenResponse(reply.body) : null;
  if (tokens === null) {
    console.error("Session refresh got an unexpected answer", reply.status);
    return { kind: "unavailable" };
  }
  return { kind: "refreshed", tokens };
}

// The API rotates the refresh token on every use, so a second call with the same one is refused and would end the session.
// Calls with one token therefore share one request, and a success is reused for a short time.
export function createRefresher(
  callApi: CallRefresh,
  now: () => number = Date.now,
): (refreshToken: string) => Promise<RefreshOutcome> {
  // WHY: module-lifetime shared state, an exception to ts-core 8 (RAG-4.6, ADR-126). It holds for one server process only.
  const entries = new Map<string, Entry>();
  return (refreshToken) => {
    for (const [token, entry] of entries) {
      if (entry.expiresAt !== null && entry.expiresAt <= now()) {
        entries.delete(token);
      }
    }
    const shared = entries.get(refreshToken);
    if (shared !== undefined) {
      return shared.outcome;
    }
    const entry: Entry = {
      outcome: callOnce(callApi, refreshToken).then((outcome) => {
        if (outcome.kind === "refreshed") {
          entry.expiresAt = now() + REUSE_MS;
        } else {
          entries.delete(refreshToken);
        }
        return outcome;
      }),
      expiresAt: null,
    };
    entries.set(refreshToken, entry);
    return entry.outcome;
  };
}
