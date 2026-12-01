# 4My Model Router Proxy — control/audio release

Release: v15.32-control-audio. Keep this entire source package together.

## Playground and compatibility repairs

The provider list is independent of saved credentials. Select an installed provider
and a saved account, or enter a request-only key. Existing databases and keys are
preserved. Draft requests no longer require a previously saved model profile.
The v15 missing endpoint mapping and optional profile-ID conversion are repaired.

Provider controls accept strict JSON and legacy shorthand, including
`--{resolution:2k, enable_prompt_expansion:false}` and single-quoted keys.
Nested objects/arrays are preserved. Invalid values and trailing commas are
rejected locally before provider submission; no expressions are executed.

## Root domains and nested URI prefixes

Use `TANK_BASE_PATH=/api` (or a nested path such as `/tools/router`) when the
reverse proxy forwards the full path. The console, assets, API, MCP, audio and
media links use that prefix. If the reverse proxy strips it, set
`TANK_PUBLIC_BASE_PATH=/api` instead. Empty values keep normal subdomain/root use.
These deployment mount settings require a restart. Do not enable gateway buffering
or shorter read timeouts for long provider requests or the live event stream.

## What is included

- Moonshine is the default local transcription engine, exposed as `moonshine-en`
  through `/v1/models` and `POST /v1/audio/transcriptions`.
- Native CPU Moonshine speech, including Kokoro voices and ZipVoice reference-voice
  cloning, is exposed as `moonshine-tts` at `POST /v1/audio/speech`.
  Use an existing account-wide router API key. No second audio key or bootstrap token.
- Local audio UI: install/update engine packages, choose defaults, discover the SDK
  voice catalog, upload a private 2–30 second reference recording with permission,
  preview voices, transcribe files, and unload models. Voice metadata/settings are
  in the existing database; reference recordings are encrypted with its existing key.
- Pocket TTS is an optional second speech engine. It requires CPU PyTorch and is
  not downloaded by installing Moonshine. No local LLM/model preloading is required.
- Engines run in a separate lazy worker. Downloads, temporary files and packages stay
  in the runtime data directory, not in the source archive or a user Documents folder.
- Compact desktop navigation/mobile tabs; retained originals open in one lightbox,
  can be downloaded or sent to Playground editing. Response JSON has copy controls.
- Optional signed `POST /v1/receipts`: capable clients report receipt after reading
  the full response. The Playground does this automatically. Other clients show
  transport send completion, NOT a false assertion that the client decoded it.
- Authenticated MCP at `/mcp`, plus discoverable agent operations at `/api/agent`.
  Skills remain client-side instructions; clients without skills still work.

## Audio setup

Open **Local audio → Install Moonshine**. FFmpeg is required for uploads other than
16 kHz mono PCM WAV and for speech outputs other than WAV/PCM. On Debian:
`apt-get install ffmpeg python3-venv`. Models download on first use.
Pinned native engine: `moonshine-voice==0.1.5`. Optional: `pocket-tts==3.3.0`.

STT is multipart: file plus optional model=moonshine-en, language and
response_format=json|verbose_json|text. TTS is JSON: input, model=moonshine-tts,
voice (built-in or your saved voice ID), response_format=wav|mp3|flac|opus|aac|pcm.
Default response is MP3. Not every OpenAI audio feature is implemented; this is
file transcription and synthesized speech, not the Realtime API.

The engine catalog advertises available models and a `ready` flag. Selecting
an uninstalled optional engine gives a setup error, never a cloud fallback.
Changing language can download another model. Cloning speed depends on the CPU;
it is not promised to be instantaneous. Use only voices you own or may use.

## Upgrade safety

Back up the existing database(s), encryption key, environment and source before
installing. Do not delete or regenerate keys. Do not install v16 over a v15 tree.
Neither archive contains credentials, databases, runtime models or retained media.
Stop/restart only after active jobs have completed; do not run two writers to an
SQLite database on different hosts. Final ZIPs belong in the CodexAssited Documents
folder; working copies and caches do not.

## Delivery limits and verification

The provider submit/poll path uses the configured long deadline (default 900s).
It polls an accepted job rather than submitting paid generations again.
Output mode defaults to passthrough; base64 remains the default image return.
Query strings override saved/global output options.

An application cannot override a reverse proxy's or client's own HTTP timeout.
A gateway 504 can still occur if that gateway cuts off the connection before the
provider finishes. Logs distinguish provider result, prepared response, send
completion, observed disconnect and optional client receipt. No packet-level or
ASGI send event proves a browser decoded a response behind a reverse proxy.
Do not regenerate a completed provider job merely to repair delivery.

Native STT, native speech, and cloning from a synthetic reference were exercised
on Debian. Automated integration tests use mocked provider requests and do not
spend provider credits. Missing provider credentials cannot be inferred or copied
from hosts this installation cannot access.

Audio reference files and temporary media caches are local encrypted files.
Database-only HA does not synchronize those files; shared media storage is still
needed for cross-node access. No SQLite-to-MySQL migration wizard is claimed here.

## v15 compatibility

The existing provider SDK modules, query controls, database, saved accounts and
profiles remain supported. For an original, uncompressed URL result:
`?ret=url&imgkey=images&passthrough=true`.

v15 agent module editing remains an administrator-only advanced feature with
backups; it is not the v16 add-only declarative provider-contract workspace.
