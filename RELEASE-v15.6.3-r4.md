# 15.6.3-r4-model-router-foundation

Target: Trixie experimental service on port 8766. Production 15.55.2 on 7555 is unchanged.

- Adds a visible Models & routing page combining saved routes, local audio models, and embedding routes.
- Moves local audio controls out of the collapsed endpoint reference.
- Adds profile-level vision fallback selection and safe, opt-in deterministic text response caching.
- Routes chat, Responses, and legacy completions through text profiles with request/response format translation when the saved provider profile uses a different text API.
- The release tag is shown in the UI and cache-busted assets.

See README.md for model and endpoint configuration. Roll back from the pre-r4 archive and SQLite snapshots under `/var/backups/tank-router` and `/var/lib/4my-model-router-v15.6.3`.
