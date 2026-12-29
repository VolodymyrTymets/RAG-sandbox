"use client";

import Link from "next/link";

// A failed call of the upload action in the browser (for example a body over the Server Action limit). The error itself is not shown or
// logged: it can carry text of the file (rule D8).
export default function UploadError({ retry }: { readonly retry: () => void }) {
  return (
    <div className="chat flex h-dvh flex-col items-center justify-center gap-4 bg-[#0e1116] px-4 text-[15px] text-[#e4e8ee]">
      <p role="alert" className="text-[#f4b4b4]">
        The file could not be sent. It may be larger than 1 MiB.
      </p>
      <div className="flex gap-4">
        <button type="button" onClick={() => retry()} className="rounded-lg border border-[#2a323d] px-4 py-2">
          Try again
        </button>
        <Link href="/upload" prefetch={false} className="self-center underline">
          Back to the upload page
        </Link>
      </div>
    </div>
  );
}
