"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useReducer, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { signOut } from "@/app/actions/auth";
import type { OpenChat } from "@/app/chat/load-chat";
import { MessageList } from "@/app/chat/message-list";
import { MAX_QUESTION_LENGTH } from "@/lib/chat-request";
import type { ChatSummary } from "@/lib/chat-response";
import { chatReducer, failureForStatus, isStreaming } from "@/lib/chat-state";
import { readChatStream } from "@/lib/chat-stream";

// How the API names a chat: the start of its first question (ADR-124).
const TITLE_LENGTH = 80;
// Closer to the end than this, the thread follows the answer as it grows; further up, the reader is left alone.
const FOLLOW_DISTANCE = 120;

const titleOf = (question: string): string => Array.from(question).slice(0, TITLE_LENGTH).join("");

type Props = {
  readonly userName: string;
  readonly isAdmin: boolean;
  readonly initialChats: readonly ChatSummary[];
  readonly initialChat: OpenChat | null;
  readonly missing: boolean;
};

// Shown as the design has them. They are the project's fixed local models and corpus (P1), not read from the API: change them with the models.
const MODEL_CHIPS: readonly string[] = ["llm qwen3:8b", "emb bge-m3", "corpus nestjs-docs"];

export function ChatView({ userName, isAdmin, initialChats, initialChat, missing }: Props) {
  const [state, dispatch] = useReducer(chatReducer, {
    sessionId: initialChat?.id ?? null,
    messages: initialChat?.messages ?? [],
  });
  const [chats, setChats] = useState(initialChats);
  const [draft, setDraft] = useState("");
  const turns = useRef(0);
  const thread = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const answering = useRef<AbortController | null>(null);
  const router = useRouter();

  const streaming = isStreaming(state);
  const question = draft.trim();
  const length = Array.from(question).length;
  const tooLong = length > MAX_QUESTION_LENGTH;
  // A chat older than the listed ones is named from its first question, as the API names it.
  const firstQuestion = state.sessionId === null ? undefined : state.messages.find((message) => message.role === "user");
  const title =
    chats.find((chat) => chat.id === state.sessionId)?.title ??
    (firstQuestion === undefined ? "New chat" : titleOf(firstQuestion.content));

  useEffect(() => {
    if (following.current && thread.current !== null) {
      thread.current.scrollTop = thread.current.scrollHeight;
    }
  }, [state.messages]);

  // Leaving the chat stops its answer, so the model stops and nothing of it reaches the page that is now shown. The cleanup
  // also runs when Cache Components keeps the page but hides it.
  useEffect(() => () => answering.current?.abort(), []);

  function stored(sessionId: string, asked: string) {
    // The address names the chat, so a reload shows it. Native history: the page is not loaded again.
    window.history.replaceState(null, "", `/?chat=${encodeURIComponent(sessionId)}`);
    setChats((current) => {
      const known = current.find((chat) => chat.id === sessionId);
      const chat = known ?? { id: sessionId, title: titleOf(asked) };
      return [chat, ...current.filter((other) => other.id !== sessionId)];
    });
  }

  async function ask(asked: string) {
    turns.current += 1;
    dispatch({ type: "asked", questionId: `new-q-${turns.current}`, answerId: `new-a-${turns.current}`, question: asked });
    setDraft("");
    following.current = true;
    const controller = new AbortController();
    answering.current = controller;
    let saved = false;
    // A question that got no answer goes back into the box, unless something new was typed meanwhile.
    const giveBack = () => setDraft((current) => (current === "" ? asked : current));
    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ question: asked, session_id: state.sessionId ?? undefined }),
        signal: controller.signal,
      });
      if (response.status === 401) {
        // Ended first: Cache Components keeps this view, and Back must not show an answer that streams for ever.
        dispatch({ type: "failed", failure: "server" });
        giveBack();
        router.push("/session/expired");
        return;
      }
      if (!response.ok || response.body === null) {
        dispatch({ type: "failed", failure: failureForStatus(response.status) });
        giveBack();
        return;
      }
      for await (const event of readChatStream(response.body)) {
        dispatch({ type: "event", event });
        if (event.kind === "done") {
          saved = true;
          stored(event.sessionId, asked);
        }
      }
      dispatch({ type: "ended" });
    } catch (error: unknown) {
      dispatch({ type: "failed", failure: "cut" });
      // A lost connection is a TypeError or a DOMException; anything else is a bug and is not hidden.
      if (!(error instanceof TypeError || error instanceof DOMException)) {
        throw error;
      }
    }
    if (!saved) {
      giveBack();
    }
  }

  function submit() {
    if (question !== "" && !tooLong && !streaming) {
      void ask(question);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submit();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends, Shift+Enter is a new line. An Enter that ends an input method's composition is neither.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <aside className="flex max-h-60 flex-col gap-4 border-b border-[#2a323d] bg-[#12171d] p-4 md:max-h-none md:w-64 md:border-r md:border-b-0">
        <p className="px-1.5 font-mono font-medium">rag/simple</p>
        <Link href="/" prefetch={false} className="rounded-lg border border-[#2a323d] bg-[#1d242d] px-3.5 py-2.5 text-sm">
          + New chat
        </Link>
        <nav aria-label="Chat history" className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
          <p className="px-2.5 pb-2 font-mono text-[11px] tracking-widest text-[#8a94a3] uppercase">History</p>
          {chats.map((chat) => (
            <Link
              key={chat.id}
              href={`/?chat=${encodeURIComponent(chat.id)}`}
              prefetch={false}
              aria-current={chat.id === state.sessionId ? "page" : undefined}
              className="truncate rounded-md p-2.5 text-sm text-[#b7c0cc] aria-[current=page]:bg-[#1d242d] aria-[current=page]:text-white"
            >
              {chat.title}
            </Link>
          ))}
        </nav>
        <Link href="/memories" prefetch={false} className="px-2.5 text-sm text-[#8a94a3]">
          What the chat remembers
        </Link>
        {isAdmin ? (
          <Link href="/upload" prefetch={false} className="flex items-center gap-2 rounded-md p-2.5 text-sm text-[#b7c0cc]">
            Documents
            <span className="ml-auto rounded border border-[#2a323d] px-1.5 py-0.5 font-mono text-[11px] text-[#8a94a3]">admin</span>
          </Link>
        ) : null}
        <form action={signOut} className="flex items-center gap-2.5 border-t border-[#2a323d] px-2.5 pt-3">
          <span className="truncate text-sm">{userName}</span>
          <button type="submit" className="ml-auto shrink-0 text-[13px] text-[#8a94a3]">
            Sign out
          </button>
        </form>
      </aside>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center gap-3 border-b border-[#2a323d] px-7 py-4">
          <h1 className="min-w-0 truncate text-base font-semibold">{missing ? "Chat not found" : title}</h1>
          <ul aria-label="Models and corpus" className="ml-auto flex flex-wrap gap-2 font-mono text-xs text-[#9aa4b2]">
            {MODEL_CHIPS.map((chip) => (
              <li key={chip} className="rounded border border-[#2a323d] px-2 py-1">
                {chip}
              </li>
            ))}
          </ul>
        </header>
        {missing ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-4 px-4">
            <p role="alert">That chat was not found.</p>
            <Link href="/" prefetch={false} className="underline">
              New chat
            </Link>
          </div>
        ) : (
          <>
            <div
              ref={thread}
              className="min-h-0 flex-1 overflow-y-auto"
              onScroll={(event) => {
                const { scrollHeight, scrollTop, clientHeight } = event.currentTarget;
                following.current = scrollHeight - scrollTop - clientHeight < FOLLOW_DISTANCE;
              }}
            >
              <div className="mx-auto flex w-full max-w-[820px] flex-col gap-7 p-7">
                {state.messages.length === 0 ? <p className="text-[#8a94a3]">Ask a question about the NestJS docs.</p> : null}
                <MessageList messages={state.messages} />
              </div>
            </div>
            <div className="border-t border-[#2a323d] px-7 pt-4 pb-6">
              <form onSubmit={onSubmit} className="mx-auto flex max-w-[820px] flex-col gap-2">
                <label htmlFor="question" className="text-xs text-[#8a94a3]">
                  Your question
                </label>
                <div className="flex items-end gap-2.5 rounded-[10px] border border-[#2a323d] bg-[#161c23] p-2.5">
                  <textarea
                    id="question"
                    rows={2}
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={onKeyDown}
                    placeholder="Ask about the NestJS docs…"
                    aria-invalid={tooLong}
                    aria-describedby="question-note"
                    className="flex-1 resize-none bg-transparent leading-normal outline-none placeholder:text-[#8a94a3]"
                  />
                  <button
                    type="submit"
                    aria-label="Send"
                    disabled={question === "" || tooLong || streaming}
                    className="size-11 shrink-0 rounded-lg bg-[#5eead4] text-[#06201c] disabled:opacity-40"
                  >
                    →
                  </button>
                </div>
                <p id="question-note" className="text-xs text-[#8a94a3]">
                  {tooLong
                    ? `The question is too long: ${length} of ${MAX_QUESTION_LENGTH} characters.`
                    : "Answers come only from the indexed NestJS docs. If nothing relevant is found, it says so."}
                </p>
              </form>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
