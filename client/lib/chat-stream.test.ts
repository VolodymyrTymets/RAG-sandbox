import assert from "node:assert/strict";
import test from "node:test";

import { readChatStream, type ChatEvent } from "./chat-stream.ts";

function bodyOf(pieces: readonly Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      for (const piece of pieces) {
        controller.enqueue(piece);
      }
      controller.close();
    },
  });
}

async function eventsOf(pieces: readonly Uint8Array[]): Promise<ChatEvent[]> {
  const events: ChatEvent[] = [];
  for await (const event of readChatStream(bodyOf(pieces))) {
    events.push(event);
  }
  return events;
}

const encode = (text: string): Uint8Array => new TextEncoder().encode(text);

const STREAM =
  'event: token\ndata: {"text":"Привіт "}\n\n' +
  ": ping\n\n" +
  'event: token\ndata: {"text":"there"}\n\n' +
  'event: sources\ndata: {"sources":[{"source_path":"pipes.md","headings":["Pipes","Validation"]}]}\n\n' +
  'event: done\ndata: {"session_id":"s-1"}\n\n';

const EXPECTED: readonly ChatEvent[] = [
  { kind: "token", text: "Привіт " },
  { kind: "token", text: "there" },
  { kind: "sources", sources: [{ sourcePath: "pipes.md", headings: ["Pipes", "Validation"] }] },
  { kind: "done", sessionId: "s-1" },
];

test("reads a whole stream and ignores comments", async () => {
  assert.deepStrictEqual(await eventsOf([encode(STREAM)]), EXPECTED);
});

test("gives the same events wherever the body is cut, also inside a character", async () => {
  const bytes = encode(STREAM);
  for (let cut = 1; cut < bytes.length; cut += 1) {
    assert.deepStrictEqual(await eventsOf([bytes.slice(0, cut), bytes.slice(cut)]), EXPECTED, `cut at byte ${cut}`);
  }
});

test("reads CRLF line ends, cut between the two", async () => {
  const bytes = encode(STREAM.replaceAll("\n", "\r\n"));
  for (let cut = 1; cut < bytes.length; cut += 1) {
    assert.deepStrictEqual(await eventsOf([bytes.slice(0, cut), bytes.slice(cut)]), EXPECTED, `cut at byte ${cut}`);
  }
});

const single: readonly { readonly name: string; readonly input: string; readonly expected: readonly ChatEvent[] }[] = [
  { name: "an error event", input: 'event: error\ndata: {"code":"SERVICE_UNAVAILABLE"}\n\n', expected: [{ kind: "error", code: "SERVICE_UNAVAILABLE" }] },
  { name: "an unknown event is ignored", input: "event: later\ndata: {}\n\n", expected: [] },
  { name: "data that is not JSON is invalid", input: "event: token\ndata: nope\n\n", expected: [{ kind: "invalid" }] },
  { name: "a token without text is invalid", input: "event: token\ndata: {}\n\n", expected: [{ kind: "invalid" }] },
  { name: "a done without a chat id is invalid", input: "event: done\ndata: {}\n\n", expected: [{ kind: "invalid" }] },
  { name: "a source with a numeric heading is invalid", input: 'event: sources\ndata: {"sources":[{"source_path":"a.md","headings":[1]}]}\n\n', expected: [{ kind: "invalid" }] },
  { name: "an event cut off before its blank line is dropped", input: 'event: token\ndata: {"text":"half"}\n', expected: [] },
];

for (const { name, input, expected } of single) {
  test(name, async () => {
    assert.deepStrictEqual(await eventsOf([encode(input)]), expected);
  });
}

test("cancels the body when the reader stops early", async () => {
  let cancelled = false;
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encode('event: token\ndata: {"text":"a"}\n\n'));
    },
    cancel() {
      cancelled = true;
    },
  });

  for await (const event of readChatStream(body)) {
    assert.equal(event.kind, "token");
    break;
  }

  assert.equal(cancelled, true);
});
