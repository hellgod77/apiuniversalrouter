# 4My Model Router Proxy v15.33-agent-access

This is the v15.32 compatibility update. Existing provider execution, account databases, keys, routes and retained media remain in place.

## New

- Signed-in Agents & diagnostics screen and public /agent.md.
- Password-confirmed one-use invitations; read-only or manage access expires within 600 seconds from creation.
- Existing router keys remain usable. Admin access can target another account explicitly; normal accounts stay isolated.
- Redacted non-provider payload capture, 3-day default retention, streaming-safe observation and GUI controls.
- Agent access to request sources and bounded systemd, kernel, application and local-audio logs.
- Exact-section blueprint retrieval and diagnostic chat using the configured internal helper.
- Public /v1/audio/models plus /api and /api/v1 model discovery aliases.

## Boundaries

Read-only personal logs still require authentication. This is not an OAuth enrollment server. Expiry revokes access, not copies an agent already downloaded. The internal helper proposes repairs; it does not silently execute them. v15 does not inherit the v17 declarative contract workspace or gain a complete embedding/RAG stack in this release.

## Upgrade

Back up databases and encryption keys first. Stop/drain active work, replace only release files, retain all runtime data and run start.sh. SQLAlchemy is an added dependency. Do not overwrite databases from development or install v17 over v15.

See docs/agent.md and docs/blueprint.md. Automated results and deployment evidence are recorded in the final handoff.

## Validation (2026-09-27)

Linux staging: 139 tests and 11 subtests passed. Tests include retained-media MCP content, capture-store failures preserving normal responses, secret redaction and scoped invitations. No paid upstream generation was submitted. The existing provider engine and runtime data are preserved.
