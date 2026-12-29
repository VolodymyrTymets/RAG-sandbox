import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { signOut } from "@/app/actions/auth";
import { loadUpload } from "@/app/upload/load-upload";
import { UploadForm } from "@/app/upload/upload-form";
import { UNEXPECTED_MESSAGE } from "@/lib/auth-response";
import { doneName, noticeFor, UPLOAD_NOTICES } from "@/lib/documents";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// Typed by hand, as on the memories page: a stale .next/dev/types does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

async function Result({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const done = doneName(params.done);
  const notice = noticeFor(params.notice);
  if (done !== null) {
    return (
      <p role="status" className="rounded-lg border border-[#1f5a52] bg-[#0d211e] px-4 py-3 text-sm text-[#5eead4]">
        Accepted as uploads/{done}. It is searchable once the ingest service has read it: a small file takes seconds, a large one a few minutes.
      </p>
    );
  }
  return notice === null ? null : (
    <p role="alert" className="rounded-lg border border-[#5c2b2b] bg-[#231416] px-4 py-3 text-sm text-[#f4b4b4]">
      {notice}
    </p>
  );
}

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

// The real session check: the API accepts the access token or it does not (the proxy only saw a cookie).
async function Upload({ searchParams }: { searchParams: SearchParams }) {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session.
    if (await hasRefreshToken()) {
      return <Problem message={UPLOAD_NOTICES.unreachable} />;
    }
    redirect("/session/expired");
  }
  const load = await loadUpload(token);
  switch (load.kind) {
    case "expired":
      redirect("/session/expired");
    case "unreachable":
      return <Problem message={UPLOAD_NOTICES.unreachable} />;
    case "unexpected":
      return <Problem message={UNEXPECTED_MESSAGE} />;
    case "not-admin":
      return <Problem message={UPLOAD_NOTICES["not-admin"]} />;
    case "ok":
      return (
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <aside className="flex flex-col gap-4 border-b border-[#2a323d] bg-[#12171d] p-4 md:w-64 md:border-r md:border-b-0">
            <p className="px-1.5 font-mono font-medium">rag/simple</p>
            <nav aria-label="Main" className="flex flex-col gap-0.5">
              <Link href="/" prefetch={false} className="rounded-md p-2.5 text-sm text-[#b7c0cc]">
                Chat
              </Link>
              <Link
                href="/upload"
                prefetch={false}
                aria-current="page"
                className="flex items-center gap-2 rounded-md bg-[#1d242d] p-2.5 text-sm text-white"
              >
                Documents
                <span className="ml-auto rounded border border-[#2a323d] px-1.5 py-0.5 font-mono text-[11px] text-[#8a94a3]">admin</span>
              </Link>
            </nav>
            <form action={signOut} className="flex items-center gap-2.5 border-t border-[#2a323d] px-2.5 pt-3 md:mt-auto">
              <span className="truncate text-sm">{load.userName}</span>
              <button type="submit" className="ml-auto shrink-0 text-[13px] text-[#8a94a3]">
                Sign out
              </button>
            </form>
          </aside>
          <main className="flex min-h-0 min-w-0 flex-1 flex-col gap-6 overflow-y-auto p-7">
            <header className="flex flex-wrap items-baseline gap-3">
              <h1 className="text-[22px] font-semibold">Documents</h1>
              <span className="text-sm text-[#9aa4b2]">Uploaded files go through the same Kafka ingestion as the seed.</span>
            </header>
            <Suspense fallback={null}>
              <Result searchParams={searchParams} />
            </Suspense>
            <UploadForm />
            <p className="font-mono text-xs text-[#9aa4b2]">uploaded → event sent → chunked → embedded</p>
            <p className="text-sm text-[#8a94a3]">
              Markdown files, each named like <code>notes.md</code>, UTF-8 text, up to 1 MiB, sent one after the other. Each is stored as <code>uploads/&lt;name&gt;</code>{" "}
              and, once the ingest service has read it, every signed-in account can find it in the chat and in the search. Sending a name
              again replaces the earlier text.
            </p>
          </main>
        </div>
      );
    default: {
      const unknown: never = load;
      throw new Error(`Unknown upload load: ${JSON.stringify(unknown)}`);
    }
  }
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
