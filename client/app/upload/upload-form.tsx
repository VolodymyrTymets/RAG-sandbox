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
      <input type="file" name="file" accept=".md,text/markdown" required aria-label="Markdown file" onChange={onChange} />
      {notice === null ? null : (
        <p role="alert" className="text-sm text-[#f4b4b4]">
          {UPLOAD_NOTICES[notice]}
        </p>
      )}
      <button type="submit" className="self-start rounded-lg border border-[#2a323d] px-4 py-2">
        Upload
      </button>
    </form>
  );
}
