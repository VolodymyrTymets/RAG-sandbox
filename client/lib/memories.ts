// Parsing of the memories list of the API (RAG-6.13, ADR-151). Everything is `unknown` until checked (ts-core 3).

export type Memory = { readonly key: string; readonly text: string; readonly updatedAt: string };

export type MemoryPage = { readonly items: readonly Memory[]; readonly total: number };

// The API's largest page. With the default `MEMORY_MAX_PER_USER` of 100 it holds every memory; above that the page says how many are shown.
export const MEMORY_PAGE_SIZE = 100;

// Keys are uuid5 strings; a strict pattern also keeps "." and ".." (which a URL path would normalise away) out of the request path.
const KEY_PATTERN = /^[A-Za-z0-9-]{1,100}$/;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseMemoryPage(body: unknown): MemoryPage | null {
  if (!isRecord(body) || !Array.isArray(body.items) || typeof body.total !== "number") {
    return null;
  }
  const items: Memory[] = [];
  for (const raw of body.items) {
    if (!isRecord(raw) || typeof raw.key !== "string" || typeof raw.text !== "string" || typeof raw.updated_at !== "string") {
      return null;
    }
    items.push({ key: raw.key, text: raw.text, updatedAt: raw.updated_at });
  }
  return { items, total: body.total };
}

// A key as a form field gives it, or null: it goes into a URL path, so an empty, too long or NUL-holding one never reaches the API.
export function memoryKeyFrom(value: FormDataEntryValue | null): string | null {
  return typeof value === "string" && KEY_PATTERN.test(value) ? value : null;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;

// "28 Dec 2026", in UTC: the server renders it, so the same text comes out whatever the viewer's time zone is.
export function formatUpdated(iso: string): string {
  const time = Date.parse(iso);
  if (Number.isNaN(time)) {
    return "";
  }
  const date = new Date(time);
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
}
