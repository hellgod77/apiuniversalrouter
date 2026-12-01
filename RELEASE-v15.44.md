# 4My Model Router v15.44 — Audio/Video Observability and Streaming

Build tag: `v15.44-audio-observability-streaming`  
Dashboard tag: `dash-v15.44-audio-observability-streaming`  
Control plane: `control-v15.44-audio-observability-streaming`

## Changes

- Request logs now label each capability and stop rendering image geometry for
  audio, transcription, speech, and video requests.
- Audio traces include uploaded-file metadata, provider-translated payload,
  provider result metadata, return format, and timings for upload, normalization,
  worker, and conversion phases. Moonshine logs separate model load, audio
  decode, and inference time to expose cold-start versus recurring latency.
- Generic model-profile audio/video requests save sanitized client payload,
  provider payload, endpoint, status, and provider response in API request details.
  Credentials, binary media, and signed URL query strings are omitted.
- Remote TTS binary responses stream from the provider to the client instead of
  being fully buffered first. Local Moonshine TTS remains a completed-file
  response because its current synthesis call returns a complete waveform.
- Open WebUI voice discovery returns the required string IDs in `voices` while
  retaining rich catalog objects in `data`; audio models include display names.
- The audio client guide documents slug URLs and how to inspect timing fields.

## Compatibility and safety

- Existing image request logging and image geometry behavior remain in place.
- No database migration is required; the existing API request `detail` JSON
  carries the additional trace fields.
- Binary media is not copied into logs. Audio files are represented by filename,
  media type, and byte count; payload text and parameters remain inspectable.
- Remote requests are not automatically retried by the streaming relay.

## Validation

The release is packaged only after the complete regression suite, Python compile
check, JavaScript syntax check, and archive-manifest verification pass.
