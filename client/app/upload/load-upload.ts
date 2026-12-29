// What the upload page needs on load: whether the signed-in account is an admin, read from the API by the Next.js server (RAG-7.2, ADR-116, ADR-153).
import "server-only";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { parseAccount } from "@/lib/auth-response";

export type UploadLoad =
  | { readonly kind: "ok"; readonly userName: string }
  | { readonly kind: "not-admin" }
  | { readonly kind: "expired" }
  | { readonly kind: "unreachable" }
  | { readonly kind: "unexpected" };

export async function loadUpload(token: string): Promise<UploadLoad> {
  try {
    const response = await apiFetch("/account", { headers: { authorization: `Bearer ${token}` } });
    if (response.status === 401) {
      return { kind: "expired" };
    }
    const account = response.ok ? parseAccount(await response.json().catch(() => null)) : null;
    if (account === null) {
      // Fixed message and the status only, never the body (rule D8).
      console.error("Account read got an unexpected answer", response.status);
      return { kind: "unexpected" };
    }
    // The page only decides what to show: the API refuses a client's upload with a 403 whatever this says.
    return account.isAdmin
      ? { kind: "ok", userName: account.name ?? account.email ?? "an account without a profile" }
      : { kind: "not-admin" };
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return { kind: "unreachable" };
    }
    throw error;
  }
}
