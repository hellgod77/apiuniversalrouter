# 15.6.3-r5.20.7

- Cloud routing has independent Connections and Models and routes tabs. Discover a compatible upstream catalog, edit model profiles in a dialog, or pair generation and editing routes under one name. API adapters remain configurable separately.
- Tank keys can list and invoke all authorized models or a saved subset. A username URI uses the same model access rules and requires a key owned by that account. The administrator can share a named router model globally with its saved upstream connection and can bulk-allow an owned model on that account's active keys.
- An administrator can change Read or Full scope in place after confirming their password. Existing credentials and scopes are retained during upgrade.
- Logs includes API traffic and access failures. Captures use bounded redaction, encryption at rest, per-capture limits, and retention by age and total capture bytes. Audio and provider routes keep their normal result transport.
- Standard and username inference API URLs accept a Tank key from the api_key or tank_key query parameter when headers do not supply one. Use a bearer header where supported. Retain query redaction at reverse proxies and clients that record URLs.
- The control and dashboard databases remain on SQLite. This upgrade does not copy runtime media, keys, or database rows into the ZIP.

- Put the saved-model selector in Internal LLM. Preserve authentication when an optional account settings request fails.
