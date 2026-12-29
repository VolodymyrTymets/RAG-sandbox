"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";

import { uploadDocument } from "@/app/actions/documents";
import { checkNameAndSize, UPLOAD_NOTICES } from "@/lib/documents";

type Picked = { readonly name: string; readonly size: number };

// The same name and size rules as the Server Action, checked before anything is sent. Without JavaScript the form still posts and the
// action checks again; the API checks last (RAG-7.1).
export function UploadForm() {
  const [picked, setPicked] = useState<Picked | null>(null);
  const notice = picked === null ? null : checkNameAndSize(picked.name, picked.size);

  function onChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.item(0);
    setPicked(file === null || file === undefined ? null : { name: file.name, size: file.size });
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    if (notice !== null) {
      event.preventDefault();
    }
  }

  return (
    <form action={uploadDocument} onSubmit={onSubmit} className="flex flex-col gap-4">
      <div className="flex flex-col items-center gap-3 rounded-xl border-[1.5px] border-dashed border-[#3a4452] bg-[#12171d] px-6 py-10 text-center">
        <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="#5eead4" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 16V4M7 9l5-5 5 5" />
          <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
        </svg>
        <p className="text-base font-medium">{picked === null ? "Choose a Markdown file" : picked.name}</p>
        <p className="text-[13px] text-[#9aa4b2]">.md only · each file becomes one document.added event</p>
        <input
          id="file"
          type="file"
          name="file"
          accept=".md,text/markdown"
          required
          aria-label="Markdown file"
          onChange={onChange}
          className="max-w-full text-sm text-[#b7c0cc] file:mr-3 file:h-11 file:cursor-pointer file:rounded-lg file:border file:border-[#2a323d] file:bg-[#1d242d] file:px-[18px] file:text-sm file:text-[#e4e8ee]"
        />
      </div>
      {notice === null ? null : (
        <p role="alert" className="rounded-lg border border-[#5c2b2b] bg-[#231416] px-4 py-3 text-sm text-[#f4b4b4]">
          {UPLOAD_NOTICES[notice]}
        </p>
      )}
      <button type="submit" className="h-11 self-start rounded-lg border border-[#2a323d] bg-[#1d242d] px-[18px] text-sm">
        Upload
      </button>
    </form>
  );
}
