# v15.30-agent-router

Fixes the global image-route first-call rejection: an explicit provider:model
or X-Tank-Provider no longer needs a saved catalog entry. Provider-prefixed
routes keep accepting raw provider model IDs. Ambiguous raw IDs are not guessed.

Back up the installation and database, extract the complete package over the
current v15 code, keep existing `.sqlite3` databases, encryption key and service
environment, and restart the existing service when requests are idle. There is
no database reset. Verify both `/health` and the GUI show v15.30-agent-router.
If a host still reports v15.25 in error responses, it is executing an older
runtime even if a folder or page title says v15.22.

Includes authenticated external agent API, provider file editing/reload,
live model bindings, payload parameter injection and log access. See
`AGENT_API.md`. Retained-image log previews, live request status, geometry,
skill envelopes and existing provider adapters are preserved.

No retry-array/string feature or prompt rewriting was added by this release.
Use `imgkey=images` for the default image input field. Query JSON belongs in
the single `params` object; it is not a provider selector.
