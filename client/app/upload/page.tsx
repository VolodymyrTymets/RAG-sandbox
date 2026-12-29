import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { uploadDocument } from "@/app/actions/documents";
import { UNREACHABLE_MESSAGE } from "@/lib/auth-response";
import { doneName, noticeFor } from "@/lib/documents";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// Typed by hand, as on the memories page: a stale .next/dev/types does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function Result({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const done = doneName(params.done);
  const notice = noticeFor(params.notice);
  if (done !== null) {
    return (
      <p role="status" className="text-sm text-[#b7e4c7]">
        Accepted as uploads/{done}. It is searchable once the ingest service has read it, usually within a minute.
      </p>
    );
  }
  return notice === null ? null : (
    <p role="alert" className="text-sm text-[#f4b4b4]">
      {notice}
    </p>
  );
}

// The real session check: the API accepts the access token or it does not (the proxy only saw a cookie).
async function Upload({ searchParams }: { searchParams: SearchParams }) {
  const token = await getAccessToken();
  if (token === null) {
    if (await hasRefreshToken()) {
      return <p role="alert" className="p-6 text-[#f4b4b4]">{UNREACHABLE_MESSAGE}</p>;
    }
    redirect("/session/expired");
  }
  return (
    <main className="mx-auto flex w-full max-w-[820px] flex-1 flex-col gap-6 overflow-y-auto p-7">
      <header className="flex items-baseline justify-between gap-4">
        <h1 className="text-xl font-semibold">Add a document</h1>
        <Link href="/" prefetch={false} className="shrink-0 text-sm text-[#8a94a3] underline">
          Back to the chat
        </Link>
      </header>
      <Suspense fallback={null}>
        <Result searchParams={searchParams} />
      </Suspense>
      <form action={uploadDocument} className="flex flex-col gap-4">
        <input type="file" name="file" accept=".md,text/markdown" required aria-label="Markdown file" />
        <button type="submit" className="self-start rounded-lg border border-[#2a323d] px-4 py-2">
          Upload
        </button>
      </form>
    </main>
  );
}

export default function UploadPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="chat flex h-dvh flex-col bg-[#0e1116] text-[15px] text-[#e4e8ee]">
      <Suspense fallback={<p className="p-6">Loading…</p>}>
        <Upload searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
