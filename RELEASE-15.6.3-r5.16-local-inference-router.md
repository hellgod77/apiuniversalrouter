# 4My Model Router 15.6.3-r5.20.1

- Added a dedicated Local inference page that groups local speech and embedding controls and clearly reports that no GGUF inference runtime is installed.
- Added local audio and MiniLM embedding routes as selectable candidates in named per-user model routers.
- Added `/api/{username}/v1` model, voice-discovery, audio-model, and OpenAI-compatible inference routes. The key must belong to the URL username; the model list contains only that user's enabled router aliases.
- Removed unassigned built-in local models from generic `/v1/models` catalogs; model exposure now follows saved user profiles and named router selections.
- Kept persistent state, provider keys, installed audio services, and the active r5.15 release unchanged pending validation.

- Removed the redundant per-engine remote URL/key cards from Local audio. Built-in audio stays internal; remote audio providers use the same generic provider account and model-profile flow as other cloud models.
- Clarified generic OpenAI-compatible account setup: set one API base URL and key, then choose model/capability and optional endpoint-path override per profile.
