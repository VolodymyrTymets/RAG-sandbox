# RAG-2.6 — Sign-in endpoint

## Problem
The scope breakdown lists 2.6 "Sign-in endpoint (method in Open questions)", done when "Admin and client get a
session/token; wrong password is refused". The method was settled by ADR-107 (email and password only, no sign-up),
and `POST /api/v1/auth/sign-in` was built and tested in RAG-1.1, including the seeded admin and client. The ticket has
no work left of its own. This spec records that, so 2.6 can be closed on evidence, as 2.4 and 2.5 were.

## Goal / business value
Ranked goal 3 (delivery speed): do not rebuild what exists. Sign-in is what the later chat routes (4.x) and the role
checks depend on.

## Scope
- in: map each part of the done-criterion to the test that proves it; run those tests and record the output; call the
  endpoint once for each seeded role against the running stack and record the request and response (rule B5); add this
  spec and `plan.md`.
- **out (explicit):** any change to `api/`, to a route, schema or test, or to CI; sign-up, OTP, password restore
  (removed by ADR-107); a client login page (`client/` is still the scaffold); changing the development password;
  updating the status in the scope doc (the maintainer's).

## Acceptance criteria
- [x] AC1 Given the seeded admin and the seeded client, when each posts its email and the development password to
      `/api/v1/auth/sign-in`, then each gets an access and a refresh token and holds its own role
      (`test_a_seeded_user_signs_in_and_holds_its_role`, `test_sign_in_with_the_right_password_gives_tokens_that_open_the_account`).
- [x] AC2 Given a seeded user, when the password is wrong, then sign-in is refused with a 401
      (`test_a_wrong_password_for_a_seeded_user_is_refused`); an unknown email gets the same body
      (`test_sign_in_failures_are_one_401_body`).
- [x] AC3 A bad request body is rejected naming the field (`test_sign_in_rejects_a_bad_body_naming_the_field`); the
      log holds no password, hash, token or email (`test_sign_in_logs_no_password_hash_token_or_email`).
- [x] AC4 Executed against the maintainer's running stack on `localhost:3001` (the separate `rag26` project was not used): a real `POST /api/v1/auth/sign-in` as `admin+d1@example.com` and as
      `client+d1@example.com` returns 200 with tokens, and a wrong password returns 401 (request and response in the PR).
- [x] AC5 `ruff check`, `ruff format --check`, `mypy`, unit, db and e2e all pass, run in this PR; the `http` tests
      named above pass.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| Second sign-in of the same user | Replaces the stored refresh hash (`test_a_second_sign_in_replaces_the_refresh_hash_of_the_first`) | existing tests |
| Docker or the stack cannot start | AC4 and the db tests cannot run; they go under "Not verified" and the ticket is not called done | rule B1 |
| A gap found while running the tests | Stop and report (rule B4); do not widen this PR | rule C1 |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | Close 2.6 as already done, or add gap-fillers | Close as done, no code, as for 2.4 and 2.5 | Yes, at approval |
| 2 | Which method (the ticket says "in Open questions") | Email and password, decided in ADR-107 | No |
| 3 | The live call (AC4) needs the stack, whose database is the maintainer's persistent volume | Do not touch it. Start the stack as a separate compose project (`EXPOSE_POSTGRES_PORT=5433 EXPOSE_REDIS_PORT=6380 EXPOSE_API_PORT=4001 docker compose -p rag26 up -d --build db redis api`, own volumes, no Kafka), call the endpoint, stop it with `down -v` on that project only, after the maintainer confirms that command (rule C4). If declined, AC4 goes under "Not verified" | Yes, at approval |
