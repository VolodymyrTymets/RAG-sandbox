import { Suspense } from "react";

import { SignInForm } from "./sign-in-form";

// Typed by hand, not with the generated PageProps<"/sign-in">: a stale .next/dev/types from an old `next dev` run does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const NOTICES: Readonly<Record<string, string>> = {
  "signout-failed": "Signed out here, but the server could not be told. Your session there ends by itself.",
};

// Reading searchParams is a request-time read, so it sits behind Suspense (cacheComponents).
async function Notice({ searchParams }: { searchParams: SearchParams }) {
  const value = (await searchParams).notice;
  const notice = typeof value === "string" ? NOTICES[value] : undefined;
  return notice === undefined ? null : <p role="status" className="rounded-lg border border-[#2a323d] bg-[#12171d] px-3 py-2.5 text-[13px] text-[#b7c0cc]">{notice}</p>;
}

export default function SignInPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="chat flex min-h-dvh flex-1 flex-col items-center justify-center gap-7 bg-[#0e1116] px-4 py-12 text-[15px] text-[#e4e8ee]">
      <p className="font-mono text-lg font-medium">rag/simple</p>
      <main className="flex w-full max-w-[380px] flex-col gap-5 rounded-xl border border-[#2a323d] bg-[#161c23] p-8">
        <div className="flex flex-col gap-1.5">
          <h1 className="text-[22px] font-semibold">Sign in</h1>
          <p className="text-sm text-[#9aa4b2]">Ask questions about the NestJS docs.</p>
        </div>
        <Suspense fallback={null}>
          <Notice searchParams={searchParams} />
        </Suspense>
        <SignInForm />
      </main>
      <p className="font-mono text-xs text-[#8a94a3]">local · qwen3:8b · bge-m3 · pgvector</p>
    </div>
  );
}
