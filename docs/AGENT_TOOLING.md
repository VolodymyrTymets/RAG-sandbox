# Agent tooling and MCP policy

> The single source of truth for what the agent may reach in this project.

## Consent
- Personal test project; there is no client. Agent tooling was set up on 2026-12-03.
- The product itself runs locally (see BUSINESS_MODEL.md). That rule is about the application, not the coding agent.

## Active MCP servers
| Server | Purpose | Data it can reach | Scope/permissions | Approved by | Rotate/expire |
|--------|---------|-------------------|-------------------|-------------|---------------|
| context7 | library docs | none (library names and questions) | read | pending maintainer review of this PR | none |
| serena | code navigation | this repo, locally | read and edit | pending maintainer review of this PR | none |

## Forbidden here
- Production systems, credentials and deploys (rule C5)
- Any server not listed above

## Notes
- Personal or user-wide MCP connectors are not part of this project's tooling.
- Secrets only via `${ENV_VAR}` in `.mcp.json`. Never inline.
- The GitHub repository is public: nothing sensitive goes into code, docs or PR text.
