"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type ChangeEvent, type DragEvent, type FormEvent } from "react";

import { uploadDocument, uploadOne } from "@/app/actions/documents";
import { checkNameAndSize, UPLOAD_NOTICES, type UploadNoticeKey } from "@/lib/documents";

type Status =
  | { readonly kind: "ready" }
  | { readonly kind: "sending" }
  | { readonly kind: "accepted" }
  | { readonly kind: "refused"; readonly notice: UploadNoticeKey };

type Item = { readonly id: string; readonly file: File; readonly status: Status };

function sizeText(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function statusText(status: Status): string {
  switch (status.kind) {
    case "ready":
      return "Ready";
    case "sending":
      return "Sending…";
    case "accepted":
      return "Accepted";
    case "refused":
      return UPLOAD_NOTICES[status.notice];
    default: {
      const unknown: never = status;
      throw new Error(`Unknown status: ${JSON.stringify(unknown)}`);
    }
  }
}

const CHIP = {
  ready: "border-[#3a4452] text-[#b7c0cc]",
  sending: "border-[#6b5420] bg-[#221c0e] text-[#fbd38d]",
  accepted: "border-[#1f5a52] bg-[#0d211e] text-[#5eead4]",
  refused: "border-[#5c2b2b] bg-[#231416] text-[#f4b4b4]",
} as const;

// One or more Markdown files, chosen or dropped, sent one request each, in order (the API takes one file per call, RAG-7.1). The same
// name and size rules as the Server Action are checked before anything is sent; the action checks again and the API last. Without
// JavaScript the form still posts the first chosen file to `uploadDocument`.
export function UploadForm() {
  const router = useRouter();
  const [items, setItems] = useState<readonly Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function add(list: FileList | null) {
    if (list === null || busy) {
      return;
    }
    const added = Array.from(list).map((file): Item => {
      const notice = checkNameAndSize(file.name, file.size);
      return { id: crypto.randomUUID(), file, status: notice === null ? { kind: "ready" } : { kind: "refused", notice } };
    });
    // A name picked again replaces the earlier row, as an upload of the same name replaces the earlier text.
    setItems((current) => [...current.filter((item) => !added.some((a) => a.file.name === item.file.name)), ...added]);
    if (input.current !== null) {
      input.current.value = "";
    }
  }

  function setStatus(id: string, status: Status) {
    setItems((current) => current.map((item) => (item.id === id ? { ...item, status } : item)));
  }

  function onChange(event: ChangeEvent<HTMLInputElement>) {
    add(event.currentTarget.files);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setOver(false);
    add(event.dataTransfer.files);
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const queue = items.filter((item) => item.status.kind === "ready");
    if (queue.length === 0) {
      return;
    }
    setBusy(true);
    for (const item of queue) {
      setStatus(item.id, { kind: "sending" });
      const body = new FormData();
      body.append("file", item.file, item.file.name);
      const outcome = await uploadOne(body);
      if (outcome.kind === "expired") {
        router.push("/session/expired");
        return;
      }
      setStatus(item.id, outcome.kind === "accepted" ? { kind: "accepted" } : { kind: "refused", notice: outcome.notice });
    }
    setBusy(false);
  }

  const readyCount = items.filter((item) => item.status.kind === "ready").length;

  return (
    <form action={uploadDocument} onSubmit={onSubmit} className="flex flex-col gap-4">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-3 rounded-xl border-[1.5px] border-dashed bg-[#12171d] px-6 py-10 text-center ${over ? "border-[#5eead4]" : "border-[#3a4452]"}`}
      >
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#5eead4" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 16V4M7 9l5-5 5 5" />
          <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
        </svg>
        <p className="text-base font-medium">Drop Markdown files here</p>
        <p className="text-[13px] text-[#9aa4b2]">.md only · each file becomes one document.added event</p>
        <input
          ref={input}
          type="file"
          name="file"
          multiple
          accept=".md,text/markdown"
          aria-label="Markdown files"
          onChange={onChange}
          className="max-w-full text-sm text-[#b7c0cc] file:mr-3 file:h-11 file:cursor-pointer file:rounded-lg file:border file:border-[#2a323d] file:bg-[#1d242d] file:px-[18px] file:text-sm file:text-[#e4e8ee]"
        />
      </div>
      {items.length === 0 ? null : (
        <ul aria-label="Files" className="divide-y divide-[#2a323d] overflow-hidden rounded-[10px] border border-[#2a323d]">
          {items.map((item) => (
            <li key={item.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm">
              <span className="font-mono text-[13px] break-all">{item.file.name}</span>
              <span className="text-[#b7c0cc]">{sizeText(item.file.size)}</span>
              <span className={`ml-auto rounded border px-2 py-0.5 text-xs ${CHIP[item.status.kind]}`}>{statusText(item.status)}</span>
              {item.status.kind === "sending" ? null : (
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Remove ${item.file.name}`}
                  onClick={() => setItems((current) => current.filter((other) => other.id !== item.id))}
                  className="text-[13px] text-[#8a94a3] disabled:opacity-50"
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <button
        type="submit"
        disabled={busy}
        className="h-11 self-start rounded-lg border border-[#2a323d] bg-[#1d242d] px-[18px] text-sm disabled:opacity-60"
      >
        {busy ? "Uploading…" : readyCount > 1 ? `Upload ${readyCount} files` : "Upload"}
      </button>
    </form>
  );
}
