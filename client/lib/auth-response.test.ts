import assert from "node:assert/strict";
import test from "node:test";

import {
  parseAccount,
  parseFieldErrors,
  parseTokenResponse,
  signInMessage,
  UNEXPECTED_MESSAGE,
  WRONG_CREDENTIALS_MESSAGE,
} from "./auth-response.ts";

// node:test has no table form, so each case is registered as its own test (testing-ts rule 3).
type Case<Input, Expected> = {
  readonly name: string;
  readonly input: Input;
  readonly expected: Expected;
};

const tokenCases: readonly Case<unknown, ReturnType<typeof parseTokenResponse>>[] = [
  {
    name: "a valid token body gives the pair",
    input: { accessToken: "a.b.c", refreshToken: "d.e.f" },
    expected: { accessToken: "a.b.c", refreshToken: "d.e.f" },
  },
  { name: "a missing refresh token is refused", input: { accessToken: "a.b.c" }, expected: null },
  { name: "a numeric token is refused", input: { accessToken: 1, refreshToken: "x" }, expected: null },
  { name: "an empty token is refused", input: { accessToken: "", refreshToken: "x" }, expected: null },
  { name: "null is refused", input: null, expected: null },
  { name: "an array is refused", input: [], expected: null },
];

for (const { name, input, expected } of tokenCases) {
  test(`parseTokenResponse: ${name}`, () => {
    assert.deepStrictEqual(parseTokenResponse(input), expected);
  });
}

const accountCases: readonly Case<unknown, ReturnType<typeof parseAccount>>[] = [
  {
    name: "a full profile gives name and email, and a missing roles key is not an admin",
    input: { profile: { firstName: "Admin", lastName: "User", email: "admin+d1@example.com" } },
    expected: { name: "Admin User", email: "admin+d1@example.com", isAdmin: false },
  },
  {
    name: "the ADMIN role makes an admin",
    input: { profile: { firstName: "Admin", lastName: "User", email: "a@example.com" }, roles: ["ADMIN"] },
    expected: { name: "Admin User", email: "a@example.com", isAdmin: true },
  },
  {
    name: "the CLIENT role alone is not an admin",
    input: { profile: { firstName: "John", lastName: "Doe", email: "c@example.com" }, roles: ["CLIENT"] },
    expected: { name: "John Doe", email: "c@example.com", isAdmin: false },
  },
  {
    name: "both roles make an admin",
    input: { profile: { firstName: "Both", lastName: null, email: null }, roles: ["ADMIN", "CLIENT"] },
    expected: { name: "Both", email: null, isAdmin: true },
  },
  {
    name: "a lower-case role is not the API's value",
    input: { profile: { firstName: "X", lastName: null, email: null }, roles: ["admin"] },
    expected: { name: "X", email: null, isAdmin: false },
  },
  {
    name: "roles that are not a list give no admin",
    input: { profile: { firstName: "X", lastName: null, email: null }, roles: "ADMIN" },
    expected: { name: "X", email: null, isAdmin: false },
  },
  {
    name: "an admin with a null profile is still an admin",
    input: { profile: null, roles: ["ADMIN"] },
    expected: { name: null, email: null, isAdmin: true },
  },
  {
    name: "a null profile still parses, with nothing to show",
    input: { profile: null },
    expected: { name: null, email: null, isAdmin: false },
  },
  {
    name: "a null email keeps the name",
    input: { profile: { firstName: "Admin", lastName: null, email: null } },
    expected: { name: "Admin", email: null, isAdmin: false },
  },
  { name: "a missing profile key is refused", input: {}, expected: null },
  { name: "a string profile is refused", input: { profile: "x" }, expected: null },
  { name: "null is refused", input: null, expected: null },
];

for (const { name, input, expected } of accountCases) {
  test(`parseAccount: ${name}`, () => {
    assert.deepStrictEqual(parseAccount(input), expected);
  });
}

const detail = (field: string, message: string): object => ({ in: "body", field, message, type: "x" });

const fieldCases: readonly Case<unknown, ReturnType<typeof parseFieldErrors>>[] = [
  {
    name: "names both wrong fields",
    input: { error: { code: "VALIDATION_FAILED", details: [detail("email", "Must be a valid email address"), detail("password", "Too short")] } },
    expected: { email: "Must be a valid email address", password: "Too short" },
  },
  {
    name: "keeps the first message of a field",
    input: { error: { details: [detail("email", "first"), detail("email", "second")] } },
    expected: { email: "first" },
  },
  { name: "ignores a field the form does not have", input: { error: { details: [detail("other", "x")] } }, expected: {} },
  { name: "ignores a body without details", input: { error: {} }, expected: {} },
  { name: "ignores null", input: null, expected: {} },
];

for (const { name, input, expected } of fieldCases) {
  test(`parseFieldErrors: ${name}`, () => {
    assert.deepStrictEqual(parseFieldErrors(input), expected);
  });
}

const messageCases: readonly Case<number, string>[] = [
  { name: "401 is the one wrong-credentials message", input: 401, expected: WRONG_CREDENTIALS_MESSAGE },
  { name: "500 is the unexpected message", input: 500, expected: UNEXPECTED_MESSAGE },
  { name: "an unknown status is the unexpected message", input: 418, expected: UNEXPECTED_MESSAGE },
];

for (const { name, input, expected } of messageCases) {
  test(`signInMessage: ${name}`, () => {
    assert.equal(signInMessage(input), expected);
  });
}
