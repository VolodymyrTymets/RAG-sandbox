# RAG-4.6 — Chat page with streaming and sources

## Problem
A signed-in user has no way to ask a question in the browser. The chat stream (RAG-4.2), the sources (4.3), the stored
chats (4.4) and the "not found in the docs" answer (4.5) exist in the API only. The web client has a sign-in page and a
page that says who is signed in. Its session also ends after 15 minutes, because it never uses the refresh token.

## Goal / business value
Goal 1 (see the RAG work end to end) and the end of Phase 4: "a signed-in user asks a question and sees a streamed answer
with its sources". Done when: an end-to-end question works in the browser.

## Scope
- in: the chat page at `/` (it replaces the "Signed in as" page), after the "RAG simple UI" design
  (<https://claude.ai/artifact/8aQSdGGifqfKuphpNRrCAq>, artboard `Main`); the streamed answer; sources under each answer;
  the list of the account's chats, opening one, "New chat"; Markdown in answers (`react-markdown`, approved 2026-12-10);
  renewing the session with the refresh token (added to this ticket on 2026-12-10); sign out.
- **out (explicit):** the "Documents" admin link and upload (Phase 7); renaming and deleting chats; paging the chat list
  beyond the 100 most recent; a stop button; Markdown tables and syntax highlighting (they need more packages); the model
  and corpus labels in the header (they would repeat server settings by hand); restyling the sign-in page; a light theme
  for the chat page; earlier turns in the prompt (6.4); any API change.

## Acceptance criteria
- [x] AC1 Given a signed-in user on `/`, when they send a question, then it appears at once and the answer grows while the
      model generates it.
- [x] AC2 Given a complete answer, then its sources are listed under it as `file › heading`; a "not found in the docs"
      answer lists none.
- [x] AC3 Given an answer with Markdown, then code blocks, inline code, lists and emphasis are formatted; raw HTML shows as
      text and no image is requested from anywhere.
- [x] AC4 Given stored chats, then they are listed most recent first; opening one shows its messages with their sources;
      a reload of the page shows the same chat; "New chat" starts an empty one.
- [x] AC5 Given an open chat (new or old), when a second question is sent, then it is stored in the same chat.
- [x] AC6 Given a failure (API or model down, an `error` event, a cut stream, a chat that is not the caller's), then a
      message says what happened, a partial answer is marked as not saved, and a question that got no answer can be sent again.
- [x] AC7 Given an empty question, or one over 2000 characters, or an answer still streaming, then nothing is sent.
- [x] AC8 Given an expired access token and a valid refresh token, when the user loads the page, sends a question or signs
      out, then it works without a sign-in.
- [x] AC9 Given a refused refresh token, then the user lands on the sign-in page; given an unreachable API, the cookies are
      kept and a message says the server is not reachable.
- [x] AC10 Given several requests at once with the same expired session, then the refresh endpoint is called once.
- [x] AC11 Browser JavaScript never sees a token, and a POST to the stream route from another origin is refused.

## Edge cases
| Case | Expected behaviour | Decided by |
|------|--------------------|-----------|
| The user leaves while an answer streams | the request is cancelled, the model stops, nothing is stored | ADR-117, ADR-124 |
| The stream ends with neither `done` nor `error` | treated as a failure: "the answer was cut off" | assumption |
| An unknown event name | ignored | ADR-117 |
| A chat with more than 100 messages | all pages are read, oldest first | assumption |
| The access token expires while an answer streams | the answer finishes; the token is checked at the start only | ADR-117 |
| Two tabs refresh at the same moment | one refresh call, both get the new tokens | AC10 |
| Refresh answers 5xx or an unreadable body | handled as "unreachable": cookies are kept | assumption |

## Open questions
| # | Question | My assumed answer | Needs a human? |
|---|----------|-------------------|----------------|
| 1 | How are answers shown? | `react-markdown` | answered 2026-12-10 |
| 2 | What happens when the access token expires? | refresh it in this ticket | answered 2026-12-10 |
| 3 | Follow the design's dark colours on the chat page only? | yes; sign-in stays as it is | no |
