# 4My Model Router 15.6.3-r5.8-cloud-model-router

## Changes
- Fixed 4K megapixel budget parsing using the existing size-tier parser.
- Added per-user named router models that bind saved chat, vision, embedding, image, and audio profiles. Optional internal-AI selection chooses only among that user's saved candidates and safely falls back.
- Added generic OpenAI-compatible cloud endpoint overrides. Abliteration or another compatible LLM service is configured as a normal upstream account, not as an image provider.
- Prompt extraction defaults to aspect_ratio only. Administrators can choose supported extraction variables, enable prompt rewriting, allowlist model IDs, and edit system-wide rewrite instructions in Settings. Query overrides can enable rewriting for one request.
- Added an AI draft helper for prompt extraction and rewrite settings. Suggestions require review and explicit save.
- Added responsive router model and cloud endpoint controls, with the release tag visible in the UI.

## Upgrade notes
- The SQLite migration adds the named-router table and preserves accounts, profiles, keys, logs, and media.
- Existing Abliteration records are retained; new connections use the generic OpenAI-compatible cloud provider with its base URL and key.
- Router aliases are private to the owning Tank user and appear in that user's /v1/models list.
