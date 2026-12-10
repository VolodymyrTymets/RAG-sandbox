import assert from "node:assert/strict";
import test from "node:test";

import { isOwnOrigin, MAX_QUESTION_LENGTH, parseChatRequest } from "./chat-request.ts";

const origins: readonly { readonly name: string; readonly origin: string | null; readonly expected: boolean }[] = [
  { name: "this server", origin: "http://localhost:3000", expected: true },
  { name: "another port", origin: "http://localhost:4000", expected: false },
  { name: "another host", origin: "http://example.invalid", expected: false },
  { name: "a missing origin", origin: null, expected: false },
  { name: "the opaque origin", origin: "null", expected: false },
];

for (const { name, origin, expected } of origins) {
  test(`isOwnOrigin: ${name}`, () => {
    assert.equal(isOwnOrigin(origin, "localhost:3000"), expected);
  });
}

const bodies: readonly { readonly name: string; readonly body: unknown; readonly expected: ReturnType<typeof parseChatRequest> }[] = [
  { name: "a question is trimmed", body: { question: "  How?  " }, expected: { question: "How?" } },
  { name: "a chat id is kept", body: { question: "How?", session_id: "s-1" }, expected: { question: "How?", session_id: "s-1" } },
  { name: "an extra field is dropped", body: { question: "How?", account: "x" }, expected: { question: "How?" } },
  { name: "a body that was not JSON is refused", body: null, expected: null },
  { name: "a string is refused", body: "How?", expected: null },
  { name: "a numeric question is refused", body: { question: 1 }, expected: null },
  { name: "an empty question is refused", body: { question: "   " }, expected: null },
  { name: "a numeric chat id is refused", body: { question: "How?", session_id: 1 }, expected: null },
  { name: "an empty chat id is refused", body: { question: "How?", session_id: "" }, expected: null },
  { name: "a question over the limit is refused", body: { question: "a".repeat(MAX_QUESTION_LENGTH + 1) }, expected: null },
  // Two UTF-16 units each, one character each: the API accepts this.
  { name: "the limit counts characters", body: { question: "😀".repeat(MAX_QUESTION_LENGTH) }, expected: { question: "😀".repeat(MAX_QUESTION_LENGTH) } },
];

for (const { name, body, expected } of bodies) {
  test(`parseChatRequest: ${name}`, () => {
    assert.deepStrictEqual(parseChatRequest(body), expected);
  });
}
