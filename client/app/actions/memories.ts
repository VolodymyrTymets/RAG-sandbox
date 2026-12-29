"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { memoryKeyFrom } from "@/lib/memories";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// Deletes one of the signed-in user's memories for good (ADR-151). A Server Function is reachable by a direct POST, so it checks the session itself.
export async function deleteMemory(formData: FormData): Promise<void> {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session (ADR-126).
    redirect((await hasRefreshToken()) ? "/memories?notice=delete-failed" : "/session/expired");
  }
  const key = memoryKeyFrom(formData.get("key"));
  if (key === null) {
    redirect("/memories?notice=delete-failed");
  }
  let failed = false;
  try {
    const response = await apiFetch(`/memories/${encodeURIComponent(key)}`, {
      method: "DELETE",
      headers: { authorization: `Bearer ${token}` },
    });
    if (response.status === 401) {
      redirect("/session/expired");
    }
    // 404 means it is already gone (deleted in another tab): the page is refreshed and shows what is left.
    failed = response.status !== 204 && response.status !== 404;
    if (failed) {
      // Fixed message and the status only (rule D8).
      console.error("Memory delete was refused by the API", response.status);
    }
  } catch (error: unknown) {
    if (!(error instanceof ApiUnreachableError)) {
      throw error;
    }
    failed = true;
  }
  if (failed) {
    redirect("/memories?notice=delete-failed");
  }
  revalidatePath("/memories");
  // Drops a failure notice left in the address by an earlier try.
  redirect("/memories");
}
