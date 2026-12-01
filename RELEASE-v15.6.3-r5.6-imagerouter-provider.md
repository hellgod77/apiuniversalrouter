# 15.6.3-r5.6: ImageRouter provider

- Added ImageRouter.io as a built-in OpenAI-compatible provider at `https://api.imagerouter.io/v1/openai`.
- Supports chat completions, Responses, image generation/edit, and video generation through the existing OpenAI-compatible transport.
- Added provider-scoped model discovery from ImageRouter’s `/v3/models` API, mapping input/output modalities and supported parameters into the model list.
- Catalog discovery uses the caller-supplied ImageRouter bearer key in memory; it is not persisted by the catalog refresh.
- Preserved the prior permanent, scoped agent setup links and one-time credential download.
