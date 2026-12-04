# RAG-1.1 — Backend module review

Approved by the maintainer with the plan (2026-12-04). "Drop" rows are removed in this ticket, except PostGIS.

| Files under `api/app/` | Verdict | Why |
|------------------------|---------|-----|
| `__init__.py`, `main.py`, `config.py`, `cli.py`, `dependencies.py`, `worker.py` | keep | app, settings, CLI, wiring, worker entry |
| `core/` except `sentry.py` (`body_limit`, `db`, `errors`, `hashing`, `logging`, `openapi`, `pagination`, `queue`, `request_id`, `security`, `security_headers`, `validation`) | keep | used by the kept features |
| `core/sentry.py` | drop | cloud service; the project is local only (P1) |
| `routers/auth.py`, `schemas/auth.py`, `services/password_auth.py`, `services/tokens.py` | keep, trimmed | password sign-in, refresh, sign-out, password change |
| OTP routes and `services/otp.py` | drop | needs SMS; no task asks for it |
| Sign-up route | drop | users are seeded (task 2.5) |
| Password restore and reset routes | drop | need email; no provider |
| `routers/notifier.py`, `schemas/notifier.py`, `services/notifier.py`, `workers/email.py`, `workers/sms.py` | drop | only OTP and password reset used them |
| `routers/`, `schemas/`, `services/` for `account`, `account_role`, `account_profile`; their models | keep | roles gate admin upload (7.1) |
| `routers/files.py`, `schemas/files.py`, `services/files.py`, `services/file_assert.py`, `models/file.py` | keep until Phase 7 | possible base for admin upload; decide there |
| `workers/ping.py`, `workers/__init__.py` | keep | "Redis as the queue" (ADR-104) |
| `models/notification.py` | drop | no service or route uses the tables |
| `models/system.py`: `DeletedHistory` | drop | nothing writes to it |
| `models/system.py`: `SeedHistory`; `seeds/` | keep | task 2.5 |
| `models/__init__.py`, `routers/__init__.py`, `schemas/__init__.py`, `services/__init__.py` | keep | packages |
| `models/auth.py`, `services/auth.py` | keep | docstring-only placeholders, not in the approved drop list |
| PostGIS (image, extension) | drop in task 1.3 | replaced by pgvector |
