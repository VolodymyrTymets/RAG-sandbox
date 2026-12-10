// The messages of the open chat and how one answer grows (RAG-4.6). No Next.js imports.
import type { ChatEvent, Source } from "./chat-stream.ts";

// Why an answer was not completed. Nothing of such a turn is stored (ADR-124).
export type Failure = "cut" | "unavailable" | "not-found" | "invalid-question" | "server";

export const FAILURE_MESSAGES: Readonly<Record<Failure, string>> = {
  cut: "The answer was cut off.",
  unavailable: "The server or the model is not available.",
  "not-found": "That chat was not found.",
  "invalid-question": "The server refused this question.",
  server: "The server answered in an unexpected way.",
};

export function failureForStatus(status: number): Failure {
  if (status === 503) {
    return "unavailable";
  }
  if (status === 404) {
    return "not-found";
  }
  return status === 422 ? "invalid-question" : "server";
}

function failureForCode(code: string): Failure {
  if (code === "SERVICE_UNAVAILABLE") {
    return "unavailable";
  }
  return code === "NOT_FOUND" ? "not-found" : "server";
}

export type Question = { readonly id: string; readonly role: "user"; readonly content: string };

export type Answer = { readonly id: string; readonly role: "assistant"; readonly content: string } & (
  | { readonly status: "streaming"; readonly sources: readonly Source[] }
  | { readonly status: "complete"; readonly sources: readonly Source[] }
  | { readonly status: "failed"; readonly failure: Failure }
);

export type Message = Question | Answer;

export type ChatState = { readonly sessionId: string | null; readonly messages: readonly Message[] };

export type ChatAction =
  | { readonly type: "asked"; readonly questionId: string; readonly answerId: string; readonly question: string }
  | { readonly type: "event"; readonly event: ChatEvent }
  | { readonly type: "failed"; readonly failure: Failure }
  // The response body ended, however it ended.
  | { readonly type: "ended" };

export function isStreaming(state: ChatState): boolean {
  const last = state.messages.at(-1);
  return last?.role === "assistant" && last.status === "streaming";
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  if (action.type === "asked") {
    // One answer at a time: the stored order of a chat is question, answer.
    if (isStreaming(state)) {
      return state;
    }
    return {
      ...state,
      messages: [
        ...state.messages,
        { id: action.questionId, role: "user", content: action.question },
        { id: action.answerId, role: "assistant", content: "", status: "streaming", sources: [] },
      ],
    };
  }

  const last = state.messages.at(-1);
  // Everything else changes the answer being written; after it is complete or failed, nothing does.
  if (last?.role !== "assistant" || last.status !== "streaming") {
    return state;
  }
  const replace = (answer: Answer, sessionId = state.sessionId): ChatState => ({
    sessionId,
    messages: [...state.messages.slice(0, -1), answer],
  });
  const fail = (failure: Failure): ChatState =>
    replace({ id: last.id, role: "assistant", content: last.content, status: "failed", failure });

  switch (action.type) {
    case "failed":
      return fail(action.failure);
    case "ended":
      return fail("cut");
    case "event": {
      const { event } = action;
      switch (event.kind) {
        case "token":
          return replace({ ...last, content: last.content + event.text });
        case "sources":
          return replace({ ...last, sources: event.sources });
        case "done":
          return replace({ ...last, status: "complete" }, event.sessionId);
        case "error":
          return fail(failureForCode(event.code));
        case "invalid":
          return fail("server");
        default: {
          const unknown: never = event;
          throw new Error(`Unknown chat event: ${JSON.stringify(unknown)}`);
        }
      }
    }
    default: {
      const unknown: never = action;
      throw new Error(`Unknown chat action: ${JSON.stringify(unknown)}`);
    }
  }
}
