import assert from "node:assert/strict";
import test from "node:test";

import { formatUpdated, memoryKeyFrom, parseMemoryPage } from "./memories.ts";

test("reads a page of memories", () => {
  const body = { items: [{ key: "k1", text: "The user uses Prisma.", updated_at: "2026-12-28T14:12:33.860698Z" }], total: 1 };

  assert.deepStrictEqual(parseMemoryPage(body), {
    items: [{ key: "k1", text: "The user uses Prisma.", updatedAt: "2026-12-28T14:12:33.860698Z" }],
    total: 1,
  });
});

test("reads an empty page", () => {
  assert.deepStrictEqual(parseMemoryPage({ items: [], total: 0 }), { items: [], total: 0 });
});

const wrongPages: readonly { readonly name: string; readonly body: unknown }[] = [
  { name: "null", body: null },
  { name: "no total", body: { items: [] } },
  { name: "an item that is not an object", body: { items: ["x"], total: 1 } },
  { name: "a numeric key", body: { items: [{ key: 1, text: "t", updated_at: "d" }], total: 1 } },
  { name: "no text", body: { items: [{ key: "k", updated_at: "d" }], total: 1 } },
  { name: "no date", body: { items: [{ key: "k", text: "t" }], total: 1 } },
];

for (const { name, body } of wrongPages) {
  test(`parseMemoryPage refuses ${name}`, () => {
    assert.equal(parseMemoryPage(body), null);
  });
}

test("a key from a form is kept, a missing or odd one is refused", () => {
  assert.equal(memoryKeyFrom("7a752d77-c5d2-53e2-b59a-d24b11792080"), "7a752d77-c5d2-53e2-b59a-d24b11792080");
  assert.equal(memoryKeyFrom(null), null);
  assert.equal(memoryKeyFrom(""), null);
  assert.equal(memoryKeyFrom("a\u0000b"), null);
  assert.equal(memoryKeyFrom(".."), null);
  assert.equal(memoryKeyFrom("a/b"), null);
  assert.equal(memoryKeyFrom("k".repeat(101)), null);
  assert.equal(memoryKeyFrom(new File([], "x")), null);
});

test("a date is written in UTC", () => {
  assert.equal(formatUpdated("2026-12-28T23:59:59Z"), "28 Dec 2026");
  assert.equal(formatUpdated("2026-01-01T00:00:00+02:00"), "31 Dec 2025");
});

test("a date that cannot be read is empty", () => {
  assert.equal(formatUpdated("not a date"), "");
});
