import { redirect } from "next/navigation";
import { Suspense } from "react";

import { signOut } from "@/app/actions/auth";
import { apiFetch, ApiUnreachableError } from "@/lib/api";
import { parseAccount, UNEXPECTED_MESSAGE, UNREACHABLE_MESSAGE } from "@/lib/auth-response";
import { getAccessToken, hasRefreshToken } from "@/lib/session";

// The real session check: the API accepts the access token or it does not (the proxy only saw a cookie).
async function Account() {
  const token = await getAccessToken();
  if (token === null) {
    // A refresh token with no access token means the proxy could not reach the API to renew it: keep the session.
    if (await hasRefreshToken()) {
      return <p role="alert" className="text-red-600">{UNREACHABLE_MESSAGE}</p>;
    }
    redirect("/session/expired");
  }
  let response: Response;
  try {
    response = await apiFetch("/account", { headers: { authorization: `Bearer ${token}` } });
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return <p role="alert" className="text-red-600">{UNREACHABLE_MESSAGE}</p>;
    }
    throw error;
  }
  if (response.status === 401) {
    redirect("/session/expired");
  }
  const account = response.ok ? parseAccount(await response.json().catch(() => null)) : null;
  if (account === null) {
    console.error("Account read got an unexpected answer", response.status);
    return <p role="alert" className="text-red-600">{UNEXPECTED_MESSAGE}</p>;
  }
  return (
    <p>
      Signed in as <strong>{account.name ?? account.email ?? "an account without a profile"}</strong>
      {account.name !== null && account.email !== null ? ` (${account.email})` : null}
    </p>
  );
}

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-6 px-4 py-16">
      <h1 className="text-2xl font-semibold">RAG sandbox</h1>
      <Suspense fallback={<p>Loading…</p>}>
        <Account />
      </Suspense>
      <form action={signOut}>
        <button type="submit" className="rounded border border-zinc-400 px-4 py-2">
          Sign out
        </button>
      </form>
    </main>
  );
}
