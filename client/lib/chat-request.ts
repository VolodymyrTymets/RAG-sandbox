// The checks of `POST /api/chat/stream` before anything is sent to the API (RAG-4.6, ADR-125). No Next.js imports.

export const MAX_QUESTION_LENGTH = 2000;

export type ChatRequest = { readonly question: string; readonly session_id?: string };

// The session cookie goes with any request from the same site, and another local app on another port is the same site.
// So the page that sent the request must be this server's own.
export function isOwnOrigin(origin: string | null, host: string | null): boolean {
  if (origin === null || host === null || !URL.canParse(origin)) {
    return false;
  }
  return new URL(origin).host === host;
}

export function parseChatRequest(body: unknown): ChatRequest | null {
  if (typeof body !== "object" || body === null || !("question" in body) || typeof body.question !== "string") {
    return null;
  }
  const question = body.question.trim();
  // Counted as the API counts: characters, not the UTF-16 units of `length`.
  const length = Array.from(question).length;
  if (length === 0 || length > MAX_QUESTION_LENGTH) {
    return null;
  }
  if (!("session_id" in body) || body.session_id === undefined) {
    return { question };
  }
  return typeof body.session_id === "string" && body.session_id !== "" ? { question, session_id: body.session_id } : null;
}
