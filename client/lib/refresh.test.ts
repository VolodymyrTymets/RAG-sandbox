import assert from "node:assert/strict";
import test from "node:test";

import { createRefresher, REUSE_MS, type CallRefresh, type RefreshReply } from "./refresh.ts";

const OK: RefreshReply = { status: 200, body: { accessToken: "new-access", refreshToken: "new-refresh" } };
const REFRESHED = { kind: "refreshed", tokens: { accessToken: "new-access", refreshToken: "new-refresh" } };

function fakeApi(...replies: readonly (RefreshReply | Error)[]): { readonly call: CallRefresh; readonly calls: string[] } {
  const calls: string[] = [];
  const call: CallRefresh = async (token) => {
    calls.push(token);
    const reply = replies[Math.min(calls.length, replies.length) - 1];
    if (reply === undefined || reply instanceof Error) {
      throw reply ?? new Error("no reply prepared");
    }
    return reply;
  };
  return { call, calls };
}

test("concurrent calls with one token share one request", async () => {
  const api = fakeApi(OK);
  const refresh = createRefresher(api.call, () => 0);

  const outcomes = await Promise.all(Array.from({ length: 10 }, () => refresh("old")));

  assert.equal(api.calls.length, 1);
  for (const outcome of outcomes) {
    assert.deepStrictEqual(outcome, REFRESHED);
  }
});

test("different tokens are not shared", async () => {
  const api = fakeApi(OK);
  const refresh = createRefresher(api.call, () => 0);

  await Promise.all([refresh("one"), refresh("two")]);

  assert.deepStrictEqual(api.calls, ["one", "two"]);
});

test("a success is reused until the reuse time ends, and not after", async () => {
  const api = fakeApi(OK, { status: 401, body: null });
  let time = 1_000;
  const refresh = createRefresher(api.call, () => time);

  await refresh("old");
  time += REUSE_MS - 1;
  assert.deepStrictEqual(await refresh("old"), REFRESHED);
  assert.equal(api.calls.length, 1);

  time += 1;
  assert.deepStrictEqual(await refresh("old"), { kind: "rejected" });
  assert.equal(api.calls.length, 2);
});

const failures: readonly { readonly name: string; readonly reply: RefreshReply | Error; readonly kind: string }[] = [
  { name: "401 is rejected", reply: { status: 401, body: null }, kind: "rejected" },
  { name: "500 is unavailable", reply: { status: 500, body: null }, kind: "unavailable" },
  { name: "a 200 without tokens is unavailable", reply: { status: 200, body: {} }, kind: "unavailable" },
  { name: "a thrown error is unavailable", reply: new Error("network"), kind: "unavailable" },
];

for (const { name, reply, kind } of failures) {
  test(`${name}, and is not cached`, async () => {
    const api = fakeApi(reply, OK);
    const refresh = createRefresher(api.call, () => 0);

    assert.deepStrictEqual(await refresh("old"), { kind });
    assert.deepStrictEqual(await refresh("old"), REFRESHED);
    assert.equal(api.calls.length, 2);
  });
}
