# ADR-103 — Authenticate with JWT access and refresh tokens

- **Date:** 2026-12-03 (recorded retroactively, not re-litigated)
- **Status:** accepted; the OTP part is superseded by ADR-107
- **Deciders:** maintainer
- **Ticket:** none

## Context
The starter kit ships password and OTP sign-in.

## Decision
HS256 access and refresh tokens with separate secrets; passwords hashed with argon2 (pwdlib); only a sha256 of the refresh token is stored.

## Consequences
- Positive: a working sign-in exists before task 2.6.
- Follow-ups: which method admin and client use is still an open question in the scope breakdown.

## Revisit when
The sign-in method is decided.
