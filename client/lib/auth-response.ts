// Parsing of the API's sign-in and account answers. No Next.js imports, so `node --test` can run it (RAG-4.1).
// Everything the API sends is `unknown` until it passes one of these checks (ts-core 3).

export type TokenPair = {
  readonly accessToken: string;
  readonly refreshToken: string;
};

// What the home page shows. Both fields can be null: the API allows a missing profile and a missing email.
export type AccountSummary = {
  readonly name: string | null;
  readonly email: string | null;
};

export type FieldErrors = {
  readonly email?: string;
  readonly password?: string;
};

export const WRONG_CREDENTIALS_MESSAGE = "Wrong email or password.";
export const UNREACHABLE_MESSAGE = "The server is not reachable.";
export const UNEXPECTED_MESSAGE = "The server answered in an unexpected way.";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonEmptyString(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

export function parseTokenResponse(body: unknown): TokenPair | null {
  if (!isRecord(body)) {
    return null;
  }
  const accessToken = nonEmptyString(body.accessToken);
  const refreshToken = nonEmptyString(body.refreshToken);
  if (accessToken === null || refreshToken === null) {
    return null;
  }
  return { accessToken, refreshToken };
}

export function parseAccount(body: unknown): AccountSummary | null {
  if (!isRecord(body)) {
    return null;
  }
  const profile = body.profile;
  if (profile === null) {
    return { name: null, email: null };
  }
  if (!isRecord(profile)) {
    return null;
  }
  const name = [nonEmptyString(profile.firstName), nonEmptyString(profile.lastName)]
    .filter((part): part is string => part !== null)
    .join(" ");
  return { name: name === "" ? null : name, email: nonEmptyString(profile.email) };
}

// The wrong fields of a 422 (`details[].field`), each with the API's own message, which never holds the submitted value.
export function parseFieldErrors(body: unknown): FieldErrors {
  if (!isRecord(body) || !isRecord(body.error) || !Array.isArray(body.error.details)) {
    return {};
  }
  let errors: FieldErrors = {};
  for (const detail of body.error.details) {
    if (!isRecord(detail)) {
      continue;
    }
    const message = nonEmptyString(detail.message);
    if (message === null) {
      continue;
    }
    if (detail.field === "email") {
      errors = { ...errors, email: errors.email ?? message };
    } else if (detail.field === "password") {
      errors = { ...errors, password: errors.password ?? message };
    }
  }
  return errors;
}

// One message for a failed sign-in. A wrong password and an unknown email are the same 401, so the page cannot tell them apart.
export function signInMessage(status: number): string {
  if (status === 401) {
    return WRONG_CREDENTIALS_MESSAGE;
  }
  return UNEXPECTED_MESSAGE;
}
