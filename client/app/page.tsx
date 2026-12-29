import { redirect } from "next/navigation";
import { Suspense } from "react";

import { signOut } from "@/app/actions/auth";
import { ChatView } from "@/app/chat/chat-view";
import { loadChat } from "@/app/chat/load-chat";
import { UNEXPECTED_MESSAGE, UNREACHABLE_MESSAGE } from "@/lib/auth-response";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// Typed by hand, as on the sign-in page: a stale .next/dev/types does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

function Problem({ message }: { message: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 px-4">
      <p role="alert" className="text-[#f4b4b4]">
        {message}
      </p>
      <form action={signOut}>
        <button type="submit" className="rounded-lg border border-[#2a323d] px-4 py-2">
          Sign out
        </button>
      </form>
    </div>
  );
}

// The real session check: the API accepts the access token or it does not (the proxy only saw a cookie).
async function Chat({ searchParams }: { searchParams: SearchParams }) {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session.
    if (await hasRefreshToken()) {
      return <Problem message={UNREACHABLE_MESSAGE} />;
    }
    redirect("/session/expired");
  }
  const value = (await searchParams).chat;
  const load = await loadChat(token, typeof value === "string" ? value : null);
  switch (load.kind) {
    case "expired":
      redirect("/session/expired");
    case "unreachable":
      return <Problem message={UNREACHABLE_MESSAGE} />;
    case "unexpected":
      return <Problem message={UNEXPECTED_MESSAGE} />;
    case "ok":
      return (
        <ChatView
          // A new key per load, so nothing typed or answered before a navigation survives it, whoever was signed in then.
          key={crypto.randomUUID()}
          userName={load.account.name ?? load.account.email ?? "an account without a profile"}
          isAdmin={load.account.isAdmin}
          initialChats={load.chats}
          initialChat={load.open}
          missing={load.missing}
        />
      );
    default: {
      const unknown: never = load;
      throw new Error(`Unknown chat load: ${JSON.stringify(unknown)}`);
    }
  }
}

export default function Home({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="chat flex h-dvh flex-col bg-[#0e1116] text-[15px] text-[#e4e8ee]">
      <Suspense fallback={<p className="p-6">Loading…</p>}>
        <Chat searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
