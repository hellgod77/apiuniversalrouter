# 4My Model Router Proxy v15.31 — delivery repair

This updates the v15 branch, including existing v15.26 installations. Keep the
existing database files, encryption key, environment, virtual environment, and
runtime/retained media. Do not install a v16 database over a v15 database.

## Changes

- Passthrough is the default output format: preserve provider bytes. Base64 is
  the default response transport, independently of format. URL and base64 inputs
  are both supported. An explicit query format still overrides saved settings.
- Admin > Settings: database-backed output format, ordered fallback formats,
  quality, WebP compression, provider deadline, poll interval, output download
  timeout/attempts, and temporary link lifetime. The model profile editor also
  has an output-format override; direct query overrides remain highest priority.
- Provider deadline defaults to 900 seconds. Retention no longer blocks the
  response, and reuses downloaded original bytes instead of downloading and
  saving both original and converted copies. No automatic paid regeneration is
  introduced by this repair.
- One live, filterable, paginated log list, original-media lightbox/download,
  detailed request/provider/response stages, and copy buttons.
- Response preparation and transport completion are separate log events.
  Disconnects are monitored during provider work. A completed ASGI send is not
  proof that the final client decoded or displayed the media; receipt remains
  explicitly unconfirmed. Retained originals remain recoverable after failure.
- Authenticated diagnostics: GET /v1/diagnostics/requests and
  GET /v1/diagnostics/requests/{request_id}. Use a router API key in the Bearer
  header. Media links accept the same key. No credentials or base64 bodies are
  exposed by the structured log. GET /api/agent lists the separate authenticated
  agent operations. This HTTP agent API is not advertised as a full MCP server.
- First-run username/password setup without a bootstrap token. Existing logins,
  accounts, provider definitions, and saved models are preserved.

## Important limits

The connected client, reverse proxy, CDN and origin must all allow a long request.
Increasing the provider deadline cannot override a gateway's shorter timeout.
Cloudflare's documented default Proxy Read Timeout is 125 seconds. A longer
sync image request needs a suitable gateway configuration or a client that uses
asynchronous job retrieval. This build does not emit an early fake success or
nonstandard whitespace heartbeat to mask gateway failures.

This is not a v16 SQLite-to-MySQL migration release. The operational settings
listed above are covered; it is not a claim that every historical environment
option has been moved into the GUI. Music-model mappings and a bundled local
LLM are not added here. Existing provider files and client skills are preserved.

## Installation and recovery

Back up first. Stop the existing service only after active requests finish, then
overlay source files from this package in the existing install directory and
start its existing service. Do not remove the data files or encryption key.
The existing image.py entry point is retained for service compatibility even
though the displayed product name is 4My Model Router Proxy.

Database changes are additive. Reverting the source files does not require
restoring an older database or discarding requests made after the upgrade.
The Debian deployment backup includes the old source and consistent SQLite
backups; protect that directory because it contains credentials and user data.
