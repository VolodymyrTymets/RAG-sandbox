// Parsing of the two stored-chat lists of the API (ADR-124). Everything is `unknown` until checked (ts-core 3). RAG-4.6.
import type { Message } from "./chat-state.ts";
import { parseSources } from "./chat-stream.ts";

export type ChatSummary = { readonly id: string; readonly title: string };

export type Page<Item> = { readonly items: readonly Item[]; readonly total: number };

export const UNTITLED = "Untitled chat";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function parsePage<Item>(body: unknown, parseItem: (item: Record<string, unknown>) => Item | null): Page<Item> | null {
  if (!isRecord(body) || !Array.isArray(body.items) || typeof body.total !== "number") {
    return null;
  }
  const items: Item[] = [];
  for (const raw of body.items) {
    const item = isRecord(raw) ? parseItem(raw) : null;
    if (item === null) {
      return null;
    }
    items.push(item);
  }
  return { items, total: body.total };
}

export function parseChatPage(body: unknown): Page<ChatSummary> | null {
  return parsePage(body, ({ id, title }) => {
    if (typeof id !== "string" || (typeof title !== "string" && title !== null)) {
      return null;
    }
    return { id, title: title ?? UNTITLED };
  });
}

export function parseMessagePage(body: unknown): Page<Message> | null {
  return parsePage<Message>(body, ({ id, role, content, sources }) => {
    if (typeof id !== "string" || typeof content !== "string") {
      return null;
    }
    if (role === "user") {
      return { id, role, content };
    }
    const parsed = role === "assistant" ? parseSources(sources) : null;
    return parsed === null ? null : { id, role: "assistant", content, status: "complete", sources: parsed };
  });
}
