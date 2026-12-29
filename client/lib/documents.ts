// The rules and the fixed messages of the upload page (RAG-7.2, ADR-153). No Next.js imports, so `node --test` can run it.
// The API checks everything again (RAG-7.1, ADR-152): these checks only save a round trip and give a plain message.

// The API's own limit, `DOCUMENT_UPLOAD_MAX_SIZE` (1 MiB).
export const UPLOAD_MAX_BYTES = 1_048_576;

// The API's name rule, as given: no base-name rewriting, so a path, a space or `.MD` is refused here and there.
export const UPLOAD_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md$/;

export const UPLOAD_NOTICES = {
  "no-file": "Choose a Markdown file first.",
  "bad-name": "The file name must start with a letter or digit, use only letters, digits, dots, dashes and underscores, and end in .md.",
  empty: "The file has no text.",
  "too-large": "The file is over 1 MiB.",
  "not-text": "The file must be UTF-8 text without NUL characters.",
  "not-admin": "Only admins can add documents.",
  "try-again": "The server could not finish the upload. Try again in a moment: sending the same file again is safe.",
  unreachable: "The server is not reachable. Try again in a moment: sending the same file again is safe.",
  failed: "The file could not be added.",
} as const;

export type UploadNoticeKey = keyof typeof UPLOAD_NOTICES;

function isNoticeKey(value: string): value is UploadNoticeKey {
  return Object.hasOwn(UPLOAD_NOTICES, value);
}

export function noticeFor(value: string | string[] | undefined): string | null {
  return typeof value === "string" && isNoticeKey(value) ? UPLOAD_NOTICES[value] : null;
}

// The name of an accepted file as the address carries it. Only text in the shape of a file name the API could accept is shown (at most
// 104 characters, no spaces, no markup), so a crafted link can put only a short word-like string on the page, as an admin's own page.
export function doneName(value: string | string[] | undefined): string | null {
  return typeof value === "string" && UPLOAD_NAME.test(value) ? value : null;
}

// What one upload came to, as the Server Action hands it back to the browser (plain strings only: it crosses the network).
export type UploadOutcome =
  | { readonly kind: "accepted"; readonly name: string }
  | { readonly kind: "expired" }
  | { readonly kind: "notice"; readonly notice: UploadNoticeKey };

export type PickedFile =
  | { readonly kind: "file"; readonly file: File; readonly name: string }
  | { readonly kind: "refused"; readonly notice: UploadNoticeKey };

// The check of a file's name and size, shared by the Server Action and the browser form.
export function checkNameAndSize(name: string, size: number): UploadNoticeKey | null {
  if (name === "" && size === 0) {
    return "no-file";
  }
  if (!UPLOAD_NAME.test(name)) {
    return "bad-name";
  }
  if (size === 0) {
    return "empty";
  }
  return size > UPLOAD_MAX_BYTES ? "too-large" : null;
}

// The `file` field of the form. An empty file input still sends a `File` with no name and no bytes.
export function pickFile(value: FormDataEntryValue | null): PickedFile {
  if (!(value instanceof File)) {
    return { kind: "refused", notice: "no-file" };
  }
  const notice = checkNameAndSize(value.name, value.size);
  return notice === null ? { kind: "file", file: value, name: value.name } : { kind: "refused", notice };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// `error.details[0].type` of the API's error body, or null. Everything is `unknown` until checked (ts-core 3).
export function errorTypeOf(body: unknown): string | null {
  if (!isRecord(body) || !isRecord(body.error) || !Array.isArray(body.error.details)) {
    return null;
  }
  const first: unknown = body.error.details[0];
  return isRecord(first) && typeof first.type === "string" ? first.type : null;
}

const TYPE_NOTICES: Readonly<Record<string, UploadNoticeKey>> = {
  document_name_not_allowed: "bad-name",
  file_too_large: "too-large",
  document_empty: "empty",
  document_not_utf8: "not-text",
  document_has_nul: "not-text",
};

// What the API's refusal means for the person. An unknown status or type is `failed`, never the body.
export function noticeForStatus(status: number, errorType: string | null): UploadNoticeKey {
  switch (status) {
    case 403:
      return "not-admin";
    case 413:
      return "too-large";
    case 422:
      return errorType !== null && Object.hasOwn(TYPE_NOTICES, errorType) ? (TYPE_NOTICES[errorType] ?? "failed") : "failed";
    case 503:
      return "try-again";
    default:
      return "failed";
  }
}
