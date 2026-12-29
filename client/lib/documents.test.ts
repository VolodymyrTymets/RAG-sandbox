import assert from "node:assert/strict";
import test from "node:test";

import {
  checkNameAndSize,
  doneName,
  errorTypeOf,
  noticeFor,
  noticeForStatus,
  pickFile,
  UPLOAD_MAX_BYTES,
  UPLOAD_NOTICES,
} from "./documents.ts";

// node:test has no table form, so each case is registered as its own test (testing-ts rule 3).
type Case<Input, Expected> = { readonly name: string; readonly input: Input; readonly expected: Expected };

const nameCases: readonly Case<readonly [string, number], ReturnType<typeof checkNameAndSize>>[] = [
  { name: "a plain name is accepted", input: ["a.md", 10], expected: null },
  { name: "a name of 100 characters stem is accepted", input: [`${"a".repeat(100)}.md`, 10], expected: null },
  { name: "a 101 character stem is a bad name", input: [`${"a".repeat(101)}.md`, 10], expected: "bad-name" },
  { name: "upper-case .MD is a bad name", input: ["a.MD", 10], expected: "bad-name" },
  { name: "a parent path is a bad name", input: ["../a.md", 10], expected: "bad-name" },
  { name: "a slash is a bad name", input: ["a/b.md", 10], expected: "bad-name" },
  { name: "a backslash is a bad name", input: ["a\\b.md", 10], expected: "bad-name" },
  { name: "a space is a bad name", input: ["a b.md", 10], expected: "bad-name" },
  { name: "a leading dot is a bad name", input: [".a.md", 10], expected: "bad-name" },
  { name: "another suffix is a bad name", input: ["a.txt", 10], expected: "bad-name" },
  { name: "no name and no bytes is no file", input: ["", 0], expected: "no-file" },
  { name: "a name with no bytes is empty", input: ["a.md", 0], expected: "empty" },
  { name: "exactly 1 MiB is accepted", input: ["a.md", UPLOAD_MAX_BYTES], expected: null },
  { name: "1 MiB and a byte is too large", input: ["a.md", UPLOAD_MAX_BYTES + 1], expected: "too-large" },
];

for (const { name, input, expected } of nameCases) {
  test(`checkNameAndSize: ${name}`, () => {
    assert.equal(checkNameAndSize(input[0], input[1]), expected);
  });
}

test("pickFile: a File that passes is kept with its name", () => {
  const file = new File(["# Title\n\nText.\n"], "notes.md");
  assert.deepStrictEqual(pickFile(file), { kind: "file", file, name: "notes.md" });
});

test("pickFile: a File of 1 MiB + 1 byte is refused as too large", () => {
  const file = new File([new Uint8Array(UPLOAD_MAX_BYTES + 1)], "big.md");
  assert.deepStrictEqual(pickFile(file), { kind: "refused", notice: "too-large" });
});

test("pickFile: a text field is not a file", () => {
  assert.deepStrictEqual(pickFile("notes.md"), { kind: "refused", notice: "no-file" });
});

test("pickFile: a missing field is not a file", () => {
  assert.deepStrictEqual(pickFile(null), { kind: "refused", notice: "no-file" });
});

test("pickFile: an empty file input is no file", () => {
  assert.deepStrictEqual(pickFile(new File([], "")), { kind: "refused", notice: "no-file" });
});

const statusCases: readonly Case<readonly [number, string | null], ReturnType<typeof noticeForStatus>>[] = [
  { name: "422 not a plain name", input: [422, "document_name_not_allowed"], expected: "bad-name" },
  { name: "422 not UTF-8", input: [422, "document_not_utf8"], expected: "not-text" },
  { name: "422 NUL byte", input: [422, "document_has_nul"], expected: "not-text" },
  { name: "422 blank text", input: [422, "document_empty"], expected: "empty" },
  { name: "422 too large by type", input: [422, "file_too_large"], expected: "too-large" },
  { name: "422 of an unknown type", input: [422, "something_new"], expected: "failed" },
  { name: "422 with no type", input: [422, null], expected: "failed" },
  { name: "413 is too large", input: [413, null], expected: "too-large" },
  { name: "403 is not an admin", input: [403, null], expected: "not-admin" },
  { name: "503 is try again", input: [503, null], expected: "try-again" },
  { name: "500 is failed", input: [500, null], expected: "failed" },
  { name: "a type named like a prototype key is failed", input: [422, "constructor"], expected: "failed" },
];

for (const { name, input, expected } of statusCases) {
  test(`noticeForStatus: ${name}`, () => {
    assert.equal(noticeForStatus(input[0], input[1]), expected);
  });
}

const typeCases: readonly Case<unknown, string | null>[] = [
  { name: "the first detail's type", input: { error: { details: [{ type: "document_empty" }] } }, expected: "document_empty" },
  { name: "no details", input: { error: { details: [] } }, expected: null },
  { name: "a numeric type", input: { error: { details: [{ type: 1 }] } }, expected: null },
  { name: "no error", input: {}, expected: null },
  { name: "null", input: null, expected: null },
];

for (const { name, input, expected } of typeCases) {
  test(`errorTypeOf: ${name}`, () => {
    assert.equal(errorTypeOf(input), expected);
  });
}

test("doneName: a name the API could have accepted is shown", () => {
  assert.equal(doneName("a.md"), "a.md");
});

test("doneName: markup and long text are not shown", () => {
  assert.equal(doneName("<b>x</b>.md"), null);
  assert.equal(doneName("Your account is safe. Call 555-0100.md"), null);
  assert.equal(doneName("a".repeat(500)), null);
});

test("doneName: a repeated parameter is not shown", () => {
  assert.equal(doneName(["a.md", "b.md"]), null);
  assert.equal(doneName(undefined), null);
});

test("noticeFor: a known key gives its message, an unknown one nothing", () => {
  assert.equal(noticeFor("empty"), UPLOAD_NOTICES.empty);
  assert.equal(noticeFor("Your account is locked"), null);
  assert.equal(noticeFor("constructor"), null);
  assert.equal(noticeFor(undefined), null);
});
