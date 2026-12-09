import { Suspense } from "react";

import { SignInForm } from "./sign-in-form";

// Typed by hand, not with the generated PageProps<"/sign-in">: a stale .next/dev/types from an old `next dev` run does not know this route.
type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const NOTICES: Readonly<Record<string, string>> = {
  "signout-failed": "Signed out here, but the server could not be told. Your session there ends by itself.",
};

// Reading searchParams is a request-time read, so it sits behind Suspense (cacheComponents).
async function Notice({ searchParams }: { searchParams: SearchParams }) {
  const value = (await searchParams).notice;
  const notice = typeof value === "string" ? NOTICES[value] : undefined;
  return notice === undefined ? null : <p role="status" className="text-sm text-zinc-600 dark:text-zinc-400">{notice}</p>;
}

export default function SignInPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 px-4 py-16">
      <h1 className="text-2xl font-semibold">Sign in</h1>
      <Suspense fallback={null}>
        <Notice searchParams={searchParams} />
      </Suspense>
      <SignInForm />
    </main>
  );
}
