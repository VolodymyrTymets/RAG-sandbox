// The browser cannot call the API itself: it has no token (ADR-116). This route adds it and passes the API's event stream
// through unchanged (RAG-4.6, ADR-125). The session was renewed, if it had to be, by proxy.ts.
import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { isOwnOrigin, parseChatRequest } from "@/lib/chat-request";
import { getAccessToken } from "@/lib/session";

// Only the status travels back: nothing of an API error body is passed on.
const PASSED_STATUSES = new Set([401, 404, 422, 503]);

function failed(status: number): Response {
  return new Response(null, { status });
}

export async function POST(request: Request): Promise<Response> {
  if (!isOwnOrigin(request.headers.get("origin"), request.headers.get("host"))) {
    return failed(403);
  }
  const chat = parseChatRequest(await request.json().catch(() => null));
  if (chat === null) {
    return failed(422);
  }
  const token = await getAccessToken();
  if (token === null) {
    return failed(401);
  }

  let upstream: Response;
  try {
    upstream = await apiFetch("/chat/stream", {
      method: "POST",
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: JSON.stringify(chat),
      // The reader leaving ends the call to the API, which then stops the model.
      signal: request.signal,
    });
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return failed(503);
    }
    if (request.signal.aborted) {
      // Nobody is there to answer: 499 is the usual code for it.
      return failed(499);
    }
    throw error;
  }

  if (!upstream.ok || upstream.body === null) {
    console.error("Chat stream was refused by the API", upstream.status);
    return failed(PASSED_STATUSES.has(upstream.status) ? upstream.status : 502);
  }
  return new Response(upstream.body, {
    headers: {
      "content-type": "text/event-stream",
      // no-transform: compressing the response would hold tokens back.
      "cache-control": "no-cache, no-transform",
    },
  });
}
