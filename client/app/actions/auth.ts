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
import { clearSession, getAccessToken, hasRefreshToken, setSession } from "@/lib/session";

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
      if (response.status !== 401) {
        // Fixed message and the status only, never the body (rule D8).
        console.error("Sign-in got an unexpected answer", response.status);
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
    console.error("Sign-in answered 200 without usable tokens");
    return { email, message: UNEXPECTED_MESSAGE };
  }
  await setSession(tokens);
  // redirect() throws, so it stays outside the try block.
  redirect("/");
}

// Always ends the session here, even when the API cannot be told: the cookies are the only thing the browser holds.
export async function signOut(): Promise<void> {
  const token = await getAccessToken();
  // A refresh token with no access token means it could not be renewed just now, so the API cannot be told.
  let told = token !== null || !(await hasRefreshToken());
  if (token !== null) {
    try {
      const response = await apiFetch("/auth/sign-out", {
        method: "POST",
        headers: { authorization: `Bearer ${token}` },
      });
      // 401 means the access token had already expired: nothing left to revoke from here.
      told = response.status === 204 || response.status === 401;
      if (!told) {
        console.error("Sign-out was refused by the API", response.status);
      }
    } catch (error: unknown) {
      if (!(error instanceof ApiUnreachableError)) {
        // Still end the session here before the error surfaces, as the comment above promises.
        await clearSession();
        throw error;
      }
      told = false;
    }
  }
  await clearSession();
  redirect(told ? "/sign-in" : "/sign-in?notice=signout-failed");
}
