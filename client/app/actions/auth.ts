"use server";

import { redirect } from "next/navigation";

import { apiFetch, ApiUnreachableError } from "@/lib/api";
import {
  parseFieldErrors,
  parseTokenResponse,
  signInMessage,
  UNEXPECTED_MESSAGE,
  UNREACHABLE_MESSAGE,
  type FieldErrors,
  type TokenPair,
} from "@/lib/auth-response";
import { setSession } from "@/lib/session";

export type SignInState = {
  readonly message?: string;
  readonly fieldErrors?: FieldErrors;
  // Sent back so the field keeps what the user typed. The password is never sent back.
  readonly email?: string;
};

export async function signIn(_previous: SignInState, formData: FormData): Promise<SignInState> {
  const emailValue = formData.get("email");
  const passwordValue = formData.get("password");
  const email = typeof emailValue === "string" ? emailValue.trim() : "";
  const password = typeof passwordValue === "string" ? passwordValue : "";

  // An empty field never reaches the API.
  if (email === "" || password === "") {
    return {
      email,
      fieldErrors: {
        ...(email === "" ? { email: "Enter your email." } : {}),
        ...(password === "" ? { password: "Enter your password." } : {}),
      },
    };
  }

  let tokens: TokenPair | null = null;
  try {
    const response = await apiFetch("/auth/sign-in", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const body: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const fieldErrors = response.status === 422 ? parseFieldErrors(body) : {};
      if (Object.keys(fieldErrors).length > 0) {
        return { email, fieldErrors };
      }
      return { email, message: signInMessage(response.status) };
    }
    tokens = parseTokenResponse(body);
  } catch (error: unknown) {
    if (error instanceof ApiUnreachableError) {
      return { email, message: UNREACHABLE_MESSAGE };
    }
    throw error;
  }

  if (tokens === null) {
    return { email, message: UNEXPECTED_MESSAGE };
  }
  await setSession(tokens);
  // redirect() throws, so it stays outside the try block.
  redirect("/");
}
