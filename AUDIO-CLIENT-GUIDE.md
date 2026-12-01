# Audio clients and private voices — v15.36 / v17.00 beta.4

## Plain-language model and processor choices

Local audio now uses normal dropdowns for model, voice, language, processor, CPU
effort, upload size, recording duration, text limit and waiting time. JSON remains
inside Advanced/Technical details, not a requirement for ordinary setup.

Text to speech lists the available engines and their compatible voices. Pocket TTS
offers CPU and, when its installed PyTorch runtime detects usable NVIDIA support,
an experimental NVIDIA option. The bundled Moonshine worker uses CPU. Edge TTS is
an online Microsoft service and does not use the router's GPU.

Speech to text > Faster Whisper shows the installed SDK's actual model list,
including small/light and larger options. A downloaded marker means the model's
weights are in that engine's local cache. Merely viewing the list downloads nothing.
Running a selected uncached model downloads it on first use. The selected model is
now honored; the older handler always used its startup model. One model is kept
loaded at a time, and concurrent requests are serialized during inference and model
switching to prevent one request from replacing another request's model.

Whisper's CPU/NVIDIA choice is checked by CTranslate2 on the machine running the
Whisper backend. Memory/precision dropdowns contain the modes reported by that
runtime. Missing drivers or GPU packages do not trigger automatic installations.
An NVIDIA card alone does not prove the necessary libraries are usable. Actual GPU
inference must be tested on a GPU-equipped host; a CPU-only host cannot verify it.

Saved defaults live in the existing database. A specific request's choices override
them. “Use saved server choice” leaves the existing backend default intact. Clients
can obtain the complete Whisper model list at `/whisper/v1/models`. The UI obtains
processor/model details from authenticated `/api/local-audio/options`, using the
bundled Whisper backend's `/v1/audio/capabilities`. Update/restart the bundled
Whisper service along with the router; older service builds do not expose these
choices. v17 can connect to the same updated private Whisper backend as v15.

The experimental Pocket GPU path follows the upstream project's documented
`model.to("cuda")` approach. It is not claimed to be faster on every machine:
https://github.com/kyutai-labs/pocket-tts#running-on-gpu . Whisper model discovery
uses `faster_whisper.utils.available_models()` from the installed SDK.

This revision adds public audio slug routes, readable engine-specific voice catalogs,
and owned voice rename/remove/restore controls. It does not change image/IMB handling.
Keep the existing database, encryption key and runtime directories during upgrades.
Do not install v17 over v15: v17 has its own setup, database and administrator account.

## Client connection values

Replace `https://your-router.example` with the router's public address, including any
reverse-proxy prefix. For example, a router mounted at `/my/api` uses
`https://your-router.example/my/api/edgetts/v1`. A client must be able to reach that
public address; localhost and engine ports are not client connection settings.

| Engine | API base URL suffix | Model ID | Operation |
| --- | --- | --- | --- |
| OpenAI Edge TTS | `/edgetts/v1` | `edge-tts` (also `tts-1`, `tts-1-hd`) | `/audio/speech` |
| Faster Whisper | `/whisper/v1` | `faster-whisper` (also `whisper-1`) | `/audio/transcriptions`, `/audio/translations` |
| Moonshine STT | `/moonshine/v1` | `moonshine-en` | `/audio/transcriptions` |
| Moonshine TTS | `/moonshine/v1` | `moonshine-tts` | `/audio/speech` |
| Pocket TTS | `/pockettts/v1` | `pocket-tts` | `/audio/speech` |

Use your **router account API key**, not the upstream service key. The router handles
the private connection to each engine. Public `GET {base}/models` works without a
key for discovery; it does not prove model weights are downloaded or synthesis works.
Speech/transcription and private voice lists require authentication. Model-scoped
keys do not automatically grant account-wide local-audio access.

All local audio model IDs also work at the router's common `/v1/audio/...` endpoints.
Aliases `tts-1` and `whisper-1` are scoped to the engine slug so they do not take over
remote providers' similarly named models at the shared endpoint.

## Voices and Nextcloud

`GET /v1/audio/voices?model=pocket-tts` returns `object: list`, `data`, and the
compatibility alias `voices`. Each record identifies its unique voice ID, readable
name, compatible model IDs, languages when known and whether it is a private clone.
Use `/edgetts/v1/audio/voices` for Edge's own catalog. The unfiltered list combines
available engines; if Edge is unavailable it returns the other voices and a warning.
Only the authenticated account's private voices appear. Recordings and reference
transcripts are not included in this catalog.

A voice list is a discovery endpoint, not part of the speech audio response. A client
must explicitly request and use it. Current upstream Nextcloud OpenAI integration
uses its configured TTS voice list rather than automatically importing this catalog.
In Nextcloud's integration settings, select the matching base URL and model above,
then add/select the **unique voice ID**, copied from Local audio > My voices.
A display name such as “Narrator” is not the voice ID. Check which configuration
controls your installed Nextcloud integration exposes; older versions may differ.

For example, Pocket speech JSON uses `model: pocket-tts`, `voice: voice-...`,
`input: your text`, `response_format: mp3`, and `speed: 1`. The response is binary
audio, not JSON. Transcription uses multipart form fields `model`, optional
`language`, optional `response_format`, and an uploaded `file`.

## Remove or rename a clone

Local audio > My voices shows each clone's name, unique ID, creation time and a
reference recording player. Rename and Remove operate by ID, not the name.
New duplicate names within one account are rejected; existing duplicates are not
deleted or silently merged. Remove hides that clone from discovery and prevents
new synthesis with it. Its encrypted recording remains recoverable under Removed
voices. Restore requires a name that does not conflict with another active clone;
rename the active conflicting voice first. No user recordings are deleted by this
upgrade. This is reversible account removal, not permanent erasure.

## Pocket TTS weight access

Some Pocket TTS cloning weights require acceptance of the model's terms by the
Hugging Face account owner: https://huggingface.co/kyutai/pocket-tts .
After accepting those terms yourself, save that account's read token in
Local audio > Engine settings > Pocket TTS cloning access. It is encrypted using
the router's existing secret store and passed only to the private audio worker.
The token is never echoed to clients. Saving or clearing it unloads an idle worker;
it is blocked while synthesis is active. The next call loads the worker with the
new access. A saved token is not proof that model access is authorized.

Edge TTS uses Microsoft's online speech service and does **not** support private
cloned voices. Use Moonshine or Pocket TTS with a voice you own or have permission
to clone. Voice compatibility and engine weight readiness are distinct.

## Administrator engine connections

The internal Edge/Faster Whisper processes may listen privately on localhost.
The router exposes their stable public slug URLs, eliminating client-facing ports.
v15 automatically reuses the managed Edge service's configured credential.
For a separate deployment, set the private engine URL and its own API key under
Engine settings > Private engine connections. Leave the key blank to retain it;
use Clear service credential to remove it. Credentials are encrypted in the database.
Never put a router account key into the backend credential field unless that backend
is itself another deliberately configured router. The caller's key is never forwarded.

This release does not install engines or weights automatically. Keep the working
services installed in their existing locations. v17 may use the same running
private engine URLs without sharing v15's database or starting duplicate workers.

Audio inference, errors and voice-library changes use the existing request audit.
Transport send completion still does not prove a third-party client decoded audio;
the built-in preview supplies its existing receipt acknowledgement after download.
Backend errors preserve their status, and timed-out synthesis is not automatically
resubmitted (to avoid duplicate work). No image provider calls are required to test
these changes.

## Open WebUI audio discovery and diagnostics

Use the router's OpenAI-compatible slug base URL and the user's router API key.
For Moonshine, set the TTS/STT base URL to `https://<router-host>/moonshine/v1`;
the model IDs are `moonshine-tts` and `moonshine-en`. The voice list is available
at `/audio/voices` and includes a string-ID `voices` array for Open WebUI plus
rich records in `data` for other clients. Pocket TTS uses `/pockettts/v1`, while
the Edge service uses `/edgetts/v1` and its own supported voice IDs.

In Logs, audio and video traces are labeled by capability rather than shown as
image geometry. Audio traces include the source filename/type/byte count, request
fields, translated provider payload, provider response metadata, output format,
and phase timings. Moonshine's first request can include model-load/download time;
the worker reports model load, audio decode, and inference separately so a cold
start can be distinguished from recurring transcription latency. File-based STT
returns a completed transcript; the current OpenAI transcription route does not
emit partial transcript events. Remote TTS audio is streamed through the router
as it arrives rather than being fully buffered before the client receives it.
