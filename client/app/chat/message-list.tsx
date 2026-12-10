import Link from "next/link";

import { AnswerMarkdown } from "@/app/chat/answer-markdown";
import { FAILURE_MESSAGES, type Answer, type Message } from "@/lib/chat-state";
import type { Source } from "@/lib/chat-stream";

const label = (source: Source): string => [source.sourcePath, ...source.headings].join(" › ");

function AnswerBlock({ answer }: { answer: Answer }) {
  return (
    <article className="flex flex-col gap-3">
      <p className="font-mono text-xs text-[#5eead4]">{answer.status === "streaming" ? "● streaming" : "answer"}</p>
      <AnswerMarkdown text={answer.content} />
      {answer.status === "failed" ? (
        <p role="alert" className="rounded-lg border border-[#5c2b2b] bg-[#231416] px-3 py-2 text-[13px] text-[#f4b4b4]">
          {FAILURE_MESSAGES[answer.failure]} This question and answer were not saved.
          {answer.failure === "not-found" ? (
            // Sending again would name the same missing chat.
            <>
              {" "}
              <Link href="/" prefetch={false} className="underline">
                Start a new chat
              </Link>
            </>
          ) : null}
        </p>
      ) : null}
      {answer.status === "complete" && answer.sources.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-[#8a94a3]">Sources</span>
          <ul className="contents">
            {answer.sources.map((source) => (
              <li
                key={JSON.stringify(source)}
                className="rounded-md border border-[#2a323d] bg-[#161c23] px-2.5 py-1 font-mono text-xs break-all text-[#c9d1db]"
              >
                {label(source)}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </article>
  );
}

export function MessageList({ messages }: { messages: readonly Message[] }) {
  return messages.map((message) =>
    message.role === "user" ? (
      <p
        key={message.id}
        className="max-w-[80%] self-end rounded-xl border border-[#2a323d] bg-[#1d242d] px-4 py-3 whitespace-pre-wrap break-words"
      >
        {message.content}
      </p>
    ) : (
      <AnswerBlock key={message.id} answer={message} />
    ),
  );
}
