// What the chat page shows on load, read from the API by the Next.js server (RAG-4.6, ADR-116, ADR-124).
import "server-only";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { parseAccount, type AccountSummary } from "@/lib/auth-response";
import { parseChatPage, parseMessagePage, type ChatSummary, type Page } from "@/lib/chat-response";
import type { Message } from "@/lib/chat-state";

// The API's largest page.
const PAGE_SIZE = 100;
// A chat id as the API makes them. It goes into a URL path, so nothing else is let through.
const CHAT_ID = /^[A-Za-z0-9-]{1,64}$/;

export type OpenChat = { readonly id: string; readonly messages: readonly Message[] };

export type ChatLoad =
  | {
      readonly kind: "ok";
      readonly account: AccountSummary;
      readonly chats: readonly ChatSummary[];
      // `null` for a new chat.
      readonly open: OpenChat | null;
      // The address named a chat that this account does not have.
      readonly missing: boolean;
    }
  | { readonly kind: "expired" }
  | { readonly kind: "unreachable" }
  | { readonly kind: "unexpected" };

// A refusal that ends the load, carried out of the nested reads.
class LoadFailure extends Error {
  readonly kind: "expired" | "unexpected";

  constructor(kind: "expired" | "unexpected") {
    super(`The chat page could not be loaded: ${kind}`);
    this.name = "LoadFailure";
    this.kind = kind;
  }
}

async function read<Result>(token: string, path: string, parse: (body: unknown) => Result | null): Promise<Result | "not-found"> {
  const response = await apiFetch(path, { headers: { authorization: `Bearer ${token}` } });
  if (response.status === 401) {
    throw new LoadFailure("expired");
  }
  if (response.status === 404) {
    return "not-found";
  }
  const result = response.ok ? parse(await response.json().catch(() => null)) : null;
  if (result === null) {
    console.error("Chat page read got an unexpected answer", response.status);
    throw new LoadFailure("unexpected");
  }
  return result;
}

async function readMessages(token: string, id: string): Promise<readonly Message[] | "not-found"> {
  const messages: Message[] = [];
  while (true) {
    const path = `/chat/sessions/${id}/messages?limit=${PAGE_SIZE}&offset=${messages.length}`;
    const page: Page<Message> | "not-found" = await read(token, path, parseMessagePage);
    if (page === "not-found") {
      return "not-found";
    }
    messages.push(...page.items);
    if (page.items.length === 0 || messages.length >= page.total) {
      return messages;
    }
  }
}

export async function loadChat(token: string, chatId: string | null): Promise<ChatLoad> {
  const wanted = chatId !== null && CHAT_ID.test(chatId) ? chatId : null;
  try {
    const [account, chats, messages] = await Promise.all([
      read(token, "/account", parseAccount),
      read(token, `/chat/sessions?limit=${PAGE_SIZE}`, parseChatPage),
      wanted === null ? null : readMessages(token, wanted),
    ]);
    if (account === "not-found" || chats === "not-found") {
      return { kind: "unexpected" };
    }
    const open = wanted !== null && messages !== null && messages !== "not-found" ? { id: wanted, messages } : null;
    return { kind: "ok", account, chats: chats.items, open, missing: chatId !== null && open === null };
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return { kind: "unreachable" };
    }
    if (error instanceof LoadFailure) {
      return { kind: error.kind };
    }
    throw error;
  }
}
