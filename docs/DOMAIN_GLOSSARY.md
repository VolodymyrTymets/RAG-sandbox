# Domain glossary

> One meaning per term. A new user-facing noun means a line here, in the same PR (rule E1).
> Drafted from the code and the scope breakdown; not yet confirmed term by term.

| Term | Code identifier | Means exactly | Not to be confused with |
|------|-----------------|---------------|-------------------------|
| Account | `Account` | a person who can sign in | the profile |
| Profile | `AccountProfile` | name, email and phone of an account | the account |
| Identity | `AccountIdentity` | password and refresh token hashes of an account | the profile |
| Admin | `AccountRoleType.ADMIN` | may (later) upload documents | |
| Client (user) | `AccountRoleType.CUSTOMER` | a user who asks questions | `client/`, the Next.js app |
| File | `File` | an uploaded image stored in Postgres | a corpus document |
| Document (planned) | none yet | one Markdown file of the corpus | `File` |
| Chunk (planned) | none yet | a piece of a document with its embedding, source file and heading path | |
| Chat session, message (planned) | none yet | a conversation; each answer stores its source chunk ids | the database session |
| Golden dataset (planned) | none yet | reviewed questions with expected answers and source chunks | |
| Baseline (planned) | none yet | run 0, the simple RAG with frozen settings | |

## Status/enum vocabularies
| Enum | Values | Meaning of each |
|------|--------|-----------------|
| `AccountRoleType` | `ADMIN`, `CUSTOMER` | administrator; ordinary user |
