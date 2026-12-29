# ADR-153 — Upload page: the role comes from `GET /account`, the upload is a Server Action, the body limit is 2 MB

- **Date:** 2026-12-29
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-7.2

## Context
The upload route exists (ADR-152) and only an admin may call it, but the web client could not tell an admin from a client: `GET /account` had no role and the access token carries none. The client keeps its tokens on the Next.js server (ADR-116), so a file has to go browser, Next.js server, API. Next.js caps the body of a Server Action at 1 MB by default, and the API takes 1 MiB.

## Decision
- **Role.** `GET /account` gains `roles`, the account's role values (`"ADMIN"`, `"CLIENT"`), sorted. It is additive, and the client reads it only to show a link on the chat page and to choose between the form and "Only admins can add documents" on `/upload`. It is a hint: every route that needs a role still checks it (a client posting the action by hand gets the API's 403, shown as the same message). No claim is added to the token, so a role change shows at once and the token format is unchanged.
- **Upload.** `/upload` is a server-rendered page with a form that posts to the Server Action `uploadDocument` (`client/app/actions/documents.ts`), as the sign-in form and the memory delete do. The action checks the session itself, checks the file name and size with the API's own rules (`client/lib/documents.ts`), forwards the file to `POST /api/v1/documents` and redirects with a fixed notice key (`?notice=`) or the accepted name (`?done=`, shown only if it is a name the API could accept). A small Client Component repeats the name and size check before submit; without JavaScript the form still posts.
- **Limit.** `experimental.serverActions.bodySizeLimit` is `"2mb"`: 1 MiB plus multipart overhead fits, and the action's own check answers a file between 1 MiB and 2 MB. A body over 2 MB is rejected by Next before the action runs: with JavaScript on, `app/upload/error.tsx` shows a fixed message; with JavaScript off the person gets Next's own generic error (an accepted gap).
- **Messages.** The page never shows an API body or the file's text: a status and an error type map to a fixed message (`noticeForStatus`), and an unknown one is "The file could not be added." (D8).

## Alternatives rejected
| Option | Why not |
|---|---|
| A `role` claim in the access token | changes the token format and goes stale until the token is renewed; a demoted admin would keep the link for up to 14 minutes |
| Show the link to everyone and let the API answer 403 | a client would see a page it can never use |
| A Route Handler like the chat stream | needs its own origin and session code and a client-side `fetch`; the action pattern is already in the repo and works without JavaScript |
| Streaming the upload to the API without a limit | the API's limit is 1 MiB; a cap above it only protects the Next.js server |

## Consequences
- Positive: an admin can add a document from the browser; 7.3 and 7.4 can use the whole flow.
- Accepted cost: the body limit of every Server Action in the client is 2 MB now, not 1 MB.
- Accepted cost: there is no upload status. The API answers 202 and has no route to ask whether the chunks exist, so the page says where the text will appear and the RUNBOOK says where to look.
- Accepted cost: still no list or delete of uploads (as in ADR-152).
- Several files (added after review, same ticket): the API takes one file per request, so the page keeps a list of the chosen or dropped files and sends them one request each, in order, through the Server Action `uploadOne`, which returns the outcome instead of redirecting. A file that fails does not stop the rest; an expired session does. Without JavaScript the form still posts to `uploadDocument` and only the first chosen file is sent. A name added twice in one list replaces the earlier row, as an upload of the same name replaces the earlier text.

## Revisit when
The API gets a status or list route for uploads, uploads need a delete, or the token gets role claims for another reason.
