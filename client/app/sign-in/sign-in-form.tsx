"use client";

import { useActionState } from "react";

import { signIn, type SignInState } from "@/app/actions/auth";

const initialState: SignInState = {};

export function SignInForm() {
  const [state, formAction, pending] = useActionState(signIn, initialState);

  return (
    <form action={formAction} className="flex flex-col gap-5" noValidate>
      <div className="flex flex-col gap-2">
        <label htmlFor="email" className="text-[13px] text-[#b7c0cc]">
          Email
        </label>
        <input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          placeholder="you@example.com"
          defaultValue={state.email ?? ""}
          aria-invalid={state.fieldErrors?.email !== undefined}
          aria-describedby="email-error"
          className="h-11 rounded-lg border border-[#2a323d] bg-[#0e1116] px-3 text-[#e4e8ee] placeholder:text-[#8a94a3]"
        />
        <p id="email-error" className="min-h-5 text-[13px] text-[#f4b4b4]">
          {state.fieldErrors?.email}
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <label htmlFor="password" className="text-[13px] text-[#b7c0cc]">
          Password
        </label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          aria-invalid={state.fieldErrors?.password !== undefined}
          aria-describedby="password-error"
          className="h-11 rounded-lg border border-[#2a323d] bg-[#0e1116] px-3 text-[#e4e8ee] placeholder:text-[#8a94a3]"
        />
        <p id="password-error" className="min-h-5 text-[13px] text-[#f4b4b4]">
          {state.fieldErrors?.password}
        </p>
      </div>
      <p role="alert" className="min-h-5 rounded-lg text-[13px] text-[#f4b4b4]">
        {state.message}
      </p>
      <button
        type="submit"
        disabled={pending}
        className="h-11 rounded-lg bg-[#5eead4] font-semibold text-[#06201c] disabled:opacity-60"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
