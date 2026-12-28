import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { deleteMemory } from "@/app/actions/memories";
import { loadMemories } from "@/app/memories/load-memories";
import { UNEXPECTED_MESSAGE, UNREACHABLE_MESSAGE } from "@/lib/auth-response";
import { formatUpdated } from "@/lib/memories";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// Typed by hand, as on the chat and sign-in pages: a stale .next/dev/types does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const NOTICES: Readonly<Record<string, string>> = {
  "delete-failed": "That memory could not be deleted. Try again in a moment.",
};

function Problem({ message }: { message: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 px-4">
      <p role="alert" className="text-[#f4b4b4]">
        {message}
      </p>
      <Link href="/" prefetch={false} className="underline">
        Back to the chat
      </Link>
    </div>
  );
}

async function Notice({ searchParams }: { searchParams: SearchParams }) {
  const value = (await searchParams).notice;
  const notice = typeof value === "string" && Object.hasOwn(NOTICES, value) ? NOTICES[value] : undefined;
  return notice === undefined ? null : (
    <p role="alert" className="text-sm text-[#f4b4b4]">
      {notice}
    </p>
  );
}

// The real session check: the API accepts the access token or it does not (the proxy only saw a cookie).
async function Memories({ searchParams }: { searchParams: SearchParams }) {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session.
    if (await hasRefreshToken()) {
      return <Problem message={UNREACHABLE_MESSAGE} />;
    }
    redirect("/session/expired");
  }
  const load = await loadMemories(token);
  switch (load.kind) {
    case "expired":
      redirect("/session/expired");
    case "unreachable":
      return <Problem message={UNREACHABLE_MESSAGE} />;
    case "unexpected":
      return <Problem message={UNEXPECTED_MESSAGE} />;
    case "ok":
      return (
        <main className="mx-auto flex w-full max-w-[820px] flex-1 flex-col gap-6 overflow-y-auto p-7">
          <header className="flex items-baseline justify-between gap-4">
            <h1 className="text-xl font-semibold">What the chat remembers about you</h1>
            <Link href="/" prefetch={false} className="shrink-0 text-sm text-[#8a94a3] underline">
              Back to the chat
            </Link>
          </header>
          <p className="text-sm text-[#8a94a3]">
            Short facts taken from your earlier chats. They help the chat understand a question that leans on something you said
            before; they are never put in the answer. Delete one and it is gone for good.
          </p>
          <Suspense fallback={null}>
            <Notice searchParams={searchParams} />
          </Suspense>
          {load.memories.length === 0 ? (
            <p className="text-[#8a94a3]">Nothing is remembered yet. Facts about you that you mention in a chat appear here.</p>
          ) : (
            <ul aria-label="Memories" className="flex flex-col gap-2.5">
              {load.memories.map((memory) => (
                <li key={memory.key} className="flex items-start gap-3 rounded-[10px] border border-[#2a323d] bg-[#161c23] p-3.5">
                  <div className="min-w-0 flex-1">
                    {/* Plain text: it is what the user said, so it is never read as Markdown or HTML. */}
                    <p className="break-words">{memory.text}</p>
                    <p className="mt-1 text-xs text-[#8a94a3]">{formatUpdated(memory.updatedAt)}</p>
                  </div>
                  <form action={deleteMemory}>
                    <input type="hidden" name="key" value={memory.key} />
                    <button
                      type="submit"
                      aria-label={`Delete the memory: ${memory.text}`}
                      className="shrink-0 rounded-lg border border-[#2a323d] px-3 py-1.5 text-sm text-[#f4b4b4]"
                    >
                      Delete
                    </button>
                  </form>
                </li>
              ))}
            </ul>
          )}
          {load.total > load.memories.length ? (
            <p className="text-xs text-[#8a94a3]">
              Showing {load.memories.length} of {load.total}.
            </p>
          ) : null}
        </main>
      );
    default: {
      const unknown: never = load;
      throw new Error(`Unknown memories load: ${JSON.stringify(unknown)}`);
    }
  }
}

export default function MemoriesPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="chat flex h-dvh flex-col bg-[#0e1116] text-[15px] text-[#e4e8ee]">
      <Suspense fallback={<p className="p-6">Loading…</p>}>
        <Memories searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
