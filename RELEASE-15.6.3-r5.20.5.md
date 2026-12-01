# 15.6.3-r5.20.5

- Log filename and @image aliases in source references. Include intended dimensions, measured provider output and measured delivery in image returns.
- Prefer declared WaveSpeed and Replicate geometry and avoid sending redundant sizing fields. Preserve an explicit pixel budget when selecting schema options.
- IMB output fit is off by default. In Admin settings choose Pillow or a local or remote endpoint. The endpoint receives multipart fields image, width and height, and must return image bytes. On an endpoint failure, Pillow matches the target. Pillow fits the image without stretching and sharpens enlargements. The provider original remains available with retention enabled.
- Disabling IMB for an image route allows an optional provider_payload JSON object for WaveSpeed and Replicate. A schema preflight failure uses the saved rules and reports rejected fields in tank_provider_payload.
- API key usage records provider-reported usage and supports an optional per-key media and token reservation policy. Use Usage and limits on the key row. Whole-key or per-IP locks return 401 with Retry-After. Unconfigured keys use the existing global media guard.
- Disabled accounts are hidden by default. API keys links to private MCP enrollment. The internal LLM can reuse a saved Chat or Responses connection.
