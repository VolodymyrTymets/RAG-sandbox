import assert from "node:assert/strict";
import test from "node:test";

import { chatReducer, failureForStatus, isStreaming, type ChatAction, type ChatState, type Failure } from "./chat-state.ts";

const EMPTY: ChatState = { sessionId: null, messages: [] };
const ASKED: ChatAction = { type: "asked", questionId: "q", answerId: "a", question: "How?" };
const SOURCES = [{ sourcePath: "pipes.md", headings: ["Pipes"] }];

const apply = (...actions: readonly ChatAction[]): ChatState => actions.reduce(chatReducer, EMPTY);
const token = (text: string): ChatAction => ({ type: "event", event: { kind: "token", text } });

test("a question adds itself and an empty streaming answer", () => {
  assert.deepStrictEqual(apply(ASKED).messages, [
    { id: "q", role: "user", content: "How?" },
    { id: "a", role: "assistant", content: "", status: "streaming", sources: [] },
  ]);
});

test("tokens, sources and done make a complete answer in a chat", () => {
  const state = apply(
    ASKED,
    token("Use "),
    token("pipes."),
    { type: "event", event: { kind: "sources", sources: SOURCES } },
    { type: "event", event: { kind: "done", sessionId: "s-1" } },
    { type: "ended" },
  );

  assert.equal(state.sessionId, "s-1");
  assert.deepStrictEqual(state.messages.at(-1), { id: "a", role: "assistant", content: "Use pipes.", status: "complete", sources: SOURCES });
  assert.equal(isStreaming(state), false);
});

test("a second question is refused while an answer streams", () => {
  assert.equal(apply(ASKED, { ...ASKED, questionId: "q2", answerId: "a2" }).messages.length, 2);
});

const failures: readonly { readonly name: string; readonly action: ChatAction; readonly failure: Failure }[] = [
  { name: "a body that ends with no done", action: { type: "ended" }, failure: "cut" },
  { name: "a failed request", action: { type: "failed", failure: "unavailable" }, failure: "unavailable" },
  { name: "an unavailable error event", action: { type: "event", event: { kind: "error", code: "SERVICE_UNAVAILABLE" } }, failure: "unavailable" },
  { name: "a not-found error event", action: { type: "event", event: { kind: "error", code: "NOT_FOUND" } }, failure: "not-found" },
  { name: "any other error event", action: { type: "event", event: { kind: "error", code: "INTERNAL_SERVER_ERROR" } }, failure: "server" },
  { name: "an invalid event", action: { type: "event", event: { kind: "invalid" } }, failure: "server" },
];

for (const { name, action, failure } of failures) {
  test(`${name} fails the answer and keeps what was written`, () => {
    const state = apply(ASKED, token("half"), action);

    assert.deepStrictEqual(state.messages.at(-1), { id: "a", role: "assistant", content: "half", status: "failed", failure });
    assert.equal(state.sessionId, null);
  });
}

test("nothing changes a failed answer", () => {
  const failed = apply(ASKED, { type: "failed", failure: "cut" });

  assert.equal(chatReducer(failed, token("late")), failed);
});

const statuses: readonly { readonly status: number; readonly failure: Failure }[] = [
  { status: 503, failure: "unavailable" },
  { status: 404, failure: "not-found" },
  { status: 422, failure: "invalid-question" },
  { status: 403, failure: "server" },
  { status: 500, failure: "server" },
];

for (const { status, failure } of statuses) {
  test(`status ${status} is ${failure}`, () => {
    assert.equal(failureForStatus(status), failure);
  });
}
