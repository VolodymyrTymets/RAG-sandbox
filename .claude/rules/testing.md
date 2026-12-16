---
description: Testing rules for every stack - what a test must prove, levels, mocking boundaries, determinism, skips, assertions.
paths:
  - "**/tests/**"
  - "**/test/**"
  - "**/__tests__/**"
  - "**/test_*.*"
  - "**/*_test.*"
  - "**/*_spec.*"
  - "**/*.test.*"
  - "**/*.spec.*"
  - "**/*.e2e-spec.*"
---

# Testing rules

The rules for every stack; a stack's `testing-<stack>.md` adds mechanics. Other files cite these by number.

## What a test is for
1. **Follow the existing tests** (rule D1): their runner, layout, helpers and naming. A second style is a cost even when it passes.
2. **Test where the thing can break.** A calculation or validation rule: a unit test. A boundary contract (status codes, payload shape, authorization): an integration test against real, disposable infrastructure. A journey across screens or services: end to end. If you cannot name what would break, do not write the test.
3. **A test proves something about the real code.** Never mock the unit under test. Fix no bug without a reproduction: a test at the level where the bug lives that fails before the fix and passes after it, or, where no test can express it, exact manual steps in the PR with the reason.

## Boundaries and determinism
4. **Substitute only boundaries:** network, third-party services, the clock, randomness, generated IDs, devices, notifications, payments. Not your own data layer in an integration test, and not the framework.
5. **A test is deterministic.** No sleeps (wait for a condition, with a limit), no unseeded randomness, no real clock. A flaky test is reported, then fixed or quarantined with a ticket in the same PR. Never re-run it until it passes.
6. **A test stands alone.** No shared mutable state, no dependence on run order or on what another test left behind, nothing written outside a temporary directory. One exception (ADR-131): an eval run in which both score tests pass adds one entry, built from their two reports, to `api/eval/scores.json`.

## What to cover
7. **Cover the paths that fail:** the error path, the boundaries (empty, one, many, maximum, absent, duplicate), the wrong user or missing role, two writers where the code allows them.
8. **One behaviour per test,** named for that behaviour, not for the function.
9. **Go through the public contract.** Assert on observable behaviour, so that a refactor that keeps behaviour keeps the test.

## Honesty
10. **Never weaken a test to get a pass** (rule B3): no skipped, focused or deleted tests and no loosened or removed assertions without a human-approved `WHY:` and a ticket.
11. **Run the affected tests** with the command map's command and report the real output (rules B1, B2). What cannot run here goes under "Not verified".
12. **Assert on values, not on booleans.** The failure message must show the cause without a debugger.
