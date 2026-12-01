# 15.6.3-r5.20.1

- Added authenticated per-account OpenAI-compatible model discovery using the saved API base URL and encrypted credential, without requiring a provider module.
- Added Select models to Provider accounts: searchable upstream model list, multiple selection, editable public names, capability choices and assignment to the selected account/user.
- Fixed streaming model-alias rewriting: httpx Response.content is read-only; Tank now builds the client response from the rewritten SSE body.
- Verified against a real Venice upstream configured through the generic cloud connection. Both /v1 and /api/v1 list and call renamed models for administrator and non-admin Tank keys.
- Verified unassigned-user model hiding and inference denial, Responses-to-Chat conversion, and streamed chat response delivery. No image generation was submitted during these checks.
- The first Hugging Face check returned provider HTTP 402 for exhausted credits; this was preserved as an upstream error rather than claimed successful.
- Saved administrator profile tank-cloud-chat uses the generic OpenAI-compatible account. Temporary verification keys were revoked and verification users disabled.
- Deployment remains Trixie port 8766 only; LocalAI and audio changes from r5.17 remain in place.
