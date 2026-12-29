// What the memories page shows on load, read from the API by the Next.js server (RAG-6.13, ADR-116, ADR-151).
import "server-only";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { MEMORY_PAGE_SIZE, parseMemoryPage, type Memory } from "@/lib/memories";

export type MemoriesLoad =
  | { readonly kind: "ok"; readonly memories: readonly Memory[]; readonly total: number }
  | { readonly kind: "expired" }
  | { readonly kind: "unreachable" }
  | { readonly kind: "unexpected" };

export async function loadMemories(token: string): Promise<MemoriesLoad> {
  try {
    const response = await apiFetch(`/memories?limit=${MEMORY_PAGE_SIZE}`, { headers: { authorization: `Bearer ${token}` } });
    if (response.status === 401) {
      return { kind: "expired" };
    }
    const page = response.ok ? parseMemoryPage(await response.json().catch(() => null)) : null;
    if (page === null) {
      // Fixed message and the status only, never the body: it holds what the user told the chat (rule D8).
      console.error("Memories read got an unexpected answer", response.status);
      return { kind: "unexpected" };
    }
    return { kind: "ok", memories: page.items, total: page.total };
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return { kind: "unreachable" };
    }
    throw error;
  }
}
