"use server";

import { redirect } from "next/navigation";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { errorTypeOf, noticeForStatus, pickFile, type UploadOutcome } from "@/lib/documents";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// The browser's way in: one file, answered with what came of it, so the page can send several in turn and show each result. It runs
// the same checks as `uploadDocument` (a Server Function is reachable by a direct POST, so each call checks the session itself).
export async function uploadOne(formData: FormData): Promise<UploadOutcome> {
  return send(formData);
}

// Sends one Markdown file to `POST /documents` (RAG-7.1, ADR-152). A Server Function is reachable by a direct POST, so it checks the
// session itself and the API still decides the role: a client gets its 403 here too (ADR-153).
export async function uploadDocument(formData: FormData): Promise<void> {
  const outcome = await send(formData);
  switch (outcome.kind) {
    case "accepted":
      redirect(`/upload?done=${encodeURIComponent(outcome.name)}`);
    case "expired":
      redirect("/session/expired");
    case "notice":
      redirect(`/upload?notice=${outcome.notice}`);
    default: {
      const unknown: never = outcome;
      throw new Error(`Unknown upload outcome: ${JSON.stringify(unknown)}`);
    }
  }
}

async function send(formData: FormData): Promise<UploadOutcome> {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session (ADR-126).
    return (await hasRefreshToken()) ? { kind: "notice", notice: "unreachable" } : { kind: "expired" };
  }
  const picked = pickFile(formData.get("file"));
  if (picked.kind === "refused") {
    return { kind: "notice", notice: picked.notice };
  }
  const body = new FormData();
  body.append("file", picked.file, picked.name);
  try {
    const response = await apiFetch("/documents", { method: "POST", headers: { authorization: `Bearer ${token}` }, body });
    if (response.status === 202) {
      return { kind: "accepted", name: picked.name };
    }
    if (response.status === 401) {
      return { kind: "expired" };
    }
    // Fixed message and the status only: the body can hold what the API says about the file (rule D8).
    console.error("Upload was refused by the API", response.status);
    const errorType = errorTypeOf(await response.json().catch(() => null));
    return { kind: "notice", notice: noticeForStatus(response.status, errorType) };
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return { kind: "notice", notice: "unreachable" };
    }
    throw error;
  }
}
