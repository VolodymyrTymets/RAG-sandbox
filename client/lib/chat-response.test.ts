import assert from "node:assert/strict";
import test from "node:test";

import { parseChatPage, parseMessagePage, UNTITLED } from "./chat-response.ts";

test("reads a page of chats and names one without a title", () => {
  const body = { items: [{ id: "1", title: "Pipes" }, { id: "2", title: null }], total: 2 };

  assert.deepStrictEqual(parseChatPage(body), {
    items: [{ id: "1", title: "Pipes" }, { id: "2", title: UNTITLED }],
    total: 2,
  });
});

test("reads questions and answers with their sources", () => {
  const body = {
    items: [
      { id: "q", role: "user", content: "How?", sources: [] },
      { id: "a", role: "assistant", content: "So.", sources: [{ source_path: "pipes.md", headings: [] }] },
    ],
    total: 2,
  };

  assert.deepStrictEqual(parseMessagePage(body)?.items, [
    { id: "q", role: "user", content: "How?" },
    { id: "a", role: "assistant", content: "So.", status: "complete", sources: [{ sourcePath: "pipes.md", headings: [] }] },
  ]);
});

const wrongChats: readonly { readonly name: string; readonly body: unknown }[] = [
  { name: "null", body: null },
  { name: "no total", body: { items: [] } },
  { name: "an item that is not an object", body: { items: ["x"], total: 1 } },
  { name: "a numeric id", body: { items: [{ id: 1, title: "x" }], total: 1 } },
];

for (const { name, body } of wrongChats) {
  test(`parseChatPage refuses ${name}`, () => {
    assert.equal(parseChatPage(body), null);
  });
}

const wrongMessages: readonly { readonly name: string; readonly item: unknown }[] = [
  { name: "an unknown role", item: { id: "1", role: "system", content: "x", sources: [] } },
  { name: "a missing content", item: { id: "1", role: "user" } },
  { name: "an answer without sources", item: { id: "1", role: "assistant", content: "x" } },
];

for (const { name, item } of wrongMessages) {
  test(`parseMessagePage refuses ${name}`, () => {
    assert.equal(parseMessagePage({ items: [item], total: 1 }), null);
  });
}
