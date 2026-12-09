import { Suspense } from "react";

import { SignInForm } from "./sign-in-form";

const NOTICES: Readonly<Record<string, string>> = {
  "signout-failed": "Signed out here, but the server could not be told. Your session there ends by itself.",
};

// Reading searchParams is a request-time read, so it sits behind Suspense (cacheComponents).
async function Notice({ searchParams }: { searchParams: PageProps<"/sign-in">["searchParams"] }) {
  const value = (await searchParams).notice;
  const notice = typeof value === "string" ? NOTICES[value] : undefined;
  return notice === undefined ? null : <p role="status" className="text-sm text-zinc-600 dark:text-zinc-400">{notice}</p>;
}

export default function SignInPage({ searchParams }: PageProps<"/sign-in">) {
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
