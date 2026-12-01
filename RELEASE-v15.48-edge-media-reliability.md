# 4My Model Router v15.48 — Edge TTS and returned-media reliability

Build date: 2026-10-14

## Changes

- Restored the configured image URL lifetime to 30 days, matching the existing UI default and retained-media behavior. Existing retained-media metadata created in the last 30 days was extended to its configured 30-day lifetime so valid encrypted outputs are reachable again.
- Raised the MCP inline media limit from 16 MiB to 32 MiB. This allows agents to receive the full image bytes for the observed 18 MiB outputs instead of receiving metadata without image pixels.
- Edge TTS was checked against the running local service and its Microsoft upstream: voice discovery returned successfully and a short synthesis returned HTTP 200 with valid MP3 data. The installed `edge-tts` runtime already included the rotating handshake values; no provider keys, router keys, or database were replaced.
- An authenticated synthesis through the router's `/edgetts/v1/audio/speech` slug returned HTTP 200 and `audio/mpeg`.
- The release tag is visible in the dashboard header and status API.

## Validation

- Verified a retained PNG returned HTTP 200 and 18,185,961 bytes both from the local listener and through `https://rtr.4my.us` after the retention correction.
- Verified Edge TTS synthesis returned HTTP 200 `audio/mpeg` with non-empty output.
- A server-originated POST using a generic urllib signature received Cloudflare 1010; repeating the same authenticated request with the OpenAI/Python client signature passed through `https://rtr.4my.us` with HTTP 200. The application route and Cloudflare path are therefore verified for the client-style request.
- No schema migration, database replacement, or API-key rotation is required.
