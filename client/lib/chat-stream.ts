// Reading the server-sent events of `POST /chat/stream` (ADR-117, ADR-122, ADR-124). No Next.js imports (RAG-4.6).

export type Source = { readonly sourcePath: string; readonly headings: readonly string[] };

export type ChatEvent =
  | { readonly kind: "token"; readonly text: string }
  | { readonly kind: "sources"; readonly sources: readonly Source[] }
  | { readonly kind: "done"; readonly sessionId: string }
  | { readonly kind: "error"; readonly code: string }
  // A known event whose data is not what the API promises.
  | { readonly kind: "invalid" };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseSources(value: unknown): readonly Source[] | null {
  if (!Array.isArray(value)) {
    return null;
  }
  const sources: Source[] = [];
  for (const item of value) {
    if (!isRecord(item) || typeof item.source_path !== "string" || !Array.isArray(item.headings)) {
      return null;
    }
    const headings = item.headings.filter((heading): heading is string => typeof heading === "string");
    if (headings.length !== item.headings.length) {
      return null;
    }
    sources.push({ sourcePath: item.source_path, headings });
  }
  return sources;
}

// `undefined` for an event name this client does not know: clients ignore those (ADR-117).
function toEvent(name: string, data: string): ChatEvent | undefined {
  if (name !== "token" && name !== "sources" && name !== "done" && name !== "error") {
    return undefined;
  }
  let body: unknown;
  try {
    body = JSON.parse(data);
  } catch (error: unknown) {
    if (error instanceof SyntaxError) {
      return { kind: "invalid" };
    }
    throw error;
  }
  if (isRecord(body)) {
    if (name === "token" && typeof body.text === "string") {
      return { kind: "token", text: body.text };
    }
    if (name === "done" && typeof body.session_id === "string" && body.session_id !== "") {
      return { kind: "done", sessionId: body.session_id };
    }
    if (name === "error" && typeof body.code === "string") {
      return { kind: "error", code: body.code };
    }
    const sources = name === "sources" ? parseSources(body.sources) : null;
    if (sources !== null) {
      return { kind: "sources", sources };
    }
  }
  return { kind: "invalid" };
}

// The events of a response body, as they arrive. A piece of the body may end anywhere, even inside a character.
export async function* readChatStream(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let name = "";
  let data: string[] = [];
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        // An event with no blank line after it was cut off, so it is dropped.
        return;
      }
      buffer += decoder.decode(value, { stream: true });
      // A "\r" at the very end may be half of "\r\n", so it waits for the next piece.
      const lines = buffer.split(/\r\n|\n|\r(?!$)/);
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (line === "") {
          const event = data.length > 0 ? toEvent(name, data.join("\n")) : undefined;
          name = "";
          data = [];
          if (event !== undefined) {
            yield event;
          }
          continue;
        }
        const colon = line.indexOf(":");
        // A line that starts with ":" is a comment: the API's keep-alive.
        const field = colon === -1 ? line : line.slice(0, colon);
        const text = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
        if (field === "event") {
          name = text;
        } else if (field === "data") {
          data.push(text);
        }
      }
    }
  } finally {
    // Also when the caller stops early: the connection is closed, so the API stops the model.
    await reader.cancel();
  }
}
