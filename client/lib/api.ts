// Server-side calls to the API (ADR-116). The tokens never reach the browser, so this module must not be imported by a Client Component.
// `server-only` is resolved by Next itself, so no package is added; a test must not import this file.
import "server-only";

export class ApiUnreachableError extends Error {
  constructor(options?: ErrorOptions) {
    super("The API could not be reached.", options);
    this.name = "ApiUnreachableError";
  }
}

function apiUrl(): string {
  const base = process.env.API_URL;
  if (base === undefined || base === "") {
    throw new Error("API_URL is not set. docker-compose.yml sets it for the client container; see docs/RUNBOOK.md.");
  }
  return base.replace(/\/+$/, "");
}

// `path` starts with "/", for example "/auth/sign-in". A network failure is an ApiUnreachableError; any HTTP status is returned as it is.
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  try {
    return await fetch(`${apiUrl()}/api/v1${path}`, { ...init, cache: "no-store" });
  } catch (error: unknown) {
    if (error instanceof TypeError) {
      // Fixed message and the class only: the request holds a password or a token (rule D8).
      console.error("API request failed", error.name);
      throw new ApiUnreachableError({ cause: error });
    }
    throw error;
  }
}
