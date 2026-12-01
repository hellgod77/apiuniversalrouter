# 4My Model Router v15.54.0 — saved profiles and image delivery

Trixie-only revision. This release keeps saved model configuration in the
profile; callers select the saved profile by its model ID and authenticate with
their Tank router key. A query string is not required. URI return controls,
when supplied, override saved profile settings for that request only.

## Changes

- Generic image profiles honor saved `client_return_mode` and
  `client_return_order`; the global defaults are both URL and base64, base64
  first. Supported one-request modes are `both`, `base64`, `url`, and
  `provider` (unchanged provider response).
- Image responses from compatible generic providers are normalized to the
  OpenAI image response shape. When provider output is a URL, the router fetches
  it over validated public HTTPS without forwarding provider credentials,
  stores the returned media using the encrypted retained-media store, and gives
  the client both a usable base64 value and a proxy URL when requested.
- Image return logs record selected mode/order and returned dimensions without
  recording image bytes.
- Version labels and asset cache tags identify this release in the UI and API.

## Limits and verification

Provider-side resolution remains provider-controlled. The router records the
requested target and actual returned dimensions; it cannot make an upstream
model return a larger bitmap merely because the provider accepted a `size`
field. No paid inference call is made as part of release validation.

The saved profile is the source of provider account, provider model, endpoint,
provider parameters, and return defaults. A query string is only an optional
per-request override, not part of the saved model's identity or required call
path.
