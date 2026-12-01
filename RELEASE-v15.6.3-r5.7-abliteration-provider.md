# 15.6.3-r5.7: Abliteration LLM provider

- Added Abliteration.ai as a built-in OpenAI-compatible text provider at `https://api.abliteration.ai/v1`.
- Supports OpenAI Chat Completions and Responses through the existing compatible transport.
- Added per-API-key model discovery from `/v1/models`; the bearer token is used in memory and the model catalog cache is isolated by a one-way key fingerprint.
- The provider slug also passes the documented Anthropic Messages endpoint through at `/abliteration/v1/messages`.
- No image or video generation support is advertised because those endpoints are not in Abliteration’s published API docs.
- Preserved the ImageRouter integration and permanent scoped agent links from prior revisions.
