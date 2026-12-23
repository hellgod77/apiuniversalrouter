# 4My Model Router | Docker test 15.6.3-r5.20.26

[Portainer import, private Git builds and startup files](RELEASE-15.6.3-r5.20.26.md)

For a local test with Docker Compose v2.24+, copy `.env.example` to `.env` and set `TANK_ADMIN_PASSWORD`. Run `docker compose up --build -d --wait` or double-click `Start-Router.cmd` on Windows. Open http://127.0.0.1:18766 and log in as admin. Keep the data volume for future starts.

4My Model Router | Linux releases

15 is the current production line. 17 is a separate LocalAI beta. Use a different server for testing the beta. Never point both services at the same data or runtime directories.

Fresh install on Debian or a dnf-based host with systemd
curl -fsSL https://dav.tech-star.io/AI/mdlrtr/instal.sh | sudo bash -s -- 15
curl -fsSL https://dav.tech-star.io/AI/mdlrtr/instal.sh | sudo bash -s -- 17

You may also download install.sh, check its SHA256 against a trusted copy, and run sudo bash install.sh 17 --port 8767. Ports default to 8766 for 15 and 8767 for 17. A fresh install requires a free port. Keep the port private until the administrator is set up. A direct ZIP install uses the install.sh inside the ZIP with --archive FILE. The ZIP does not bundle Python wheels, LocalAI binaries, models or account data.

Updates
Use the active service's virtual environment and code directory. Run .venv/bin/python update.py --check to list files. Use --stage from a writable directory to produce a verified ZIP without switching. --apply is an explicit root action for a newer signed release of the same channel. It stages a sibling directory and switches the systemd working directory only after checking hashes and dependencies. If health fails, the previous unit configuration is restored. Database changes still need separate backups. Do not delete any referenced virtual environment. For an older or custom service specify --service NAME (without .service) and --port NUMBER. The Trixie service is 4my-model-router-v15.6.3 and uses a shared venv. Never update the running folder in place.

Mirror migration
Copy this directory unchanged including objects, v15 and v17. IIS must return .sh and .txt verbatim over HTTPS without login, rewriting, content injection or redirects to a login page. Browsing can be disabled. Do not cache v15/current.txt, v17/current.txt or the bootstrap scripts. Objects are immutable. Change the origin in /etc/4my-router/v15.json or v17.json, or supply --origin https://new-host/AI/mdlrtr on install, check or apply. For a fresh mirror with no edits, use curl -fsSL https://new-host/AI/mdlrtr/instal.sh | sudo bash -s -- 15 --origin https://new-host/AI/mdlrtr
The bootstrap is trusted on first download. Verify it separately when moving hosts. Thereafter the installed public key authenticates signed inventories. Never place the signing key or any API credentials on the mirror.


# 4My Model Router · 15.6.3-r5.20.26

## Model access for API keys

In **Workspace → API keys**, use **Model groups** to create a named set. Pick one or more groups when issuing a key, or choose **Model access** on an existing key to edit its groups and individual models. The key sees the union of these selections within its account's permissions. Group changes apply to every linked key immediately. Removing the last grant leaves an empty model list. A new key without selections cannot run models, even with an exact model ID.

Upgrading preserves the existing access of unrestricted keys as an editable snapshot called **Existing models**. Models added later require an explicit grant. Existing explicit selections and expiration dates stay in place.

New keys default to **Never** for an administrator and **60 days** for other accounts. Enter a whole number of days from 1 to 3650, or **-1** for no expiry. The same defaults apply when creating agent links. The one-time credential file can be downloaded once. Afterward, use the key directly until it expires or you revoke it.

## Find a feature

- **Local inference → Installed** lists the engines on this machine. Start or stop Edge TTS and Faster Whisper here. Edge still uses Microsoft's online service. Whisper, Moonshine and Pocket use the machine's own resources. MiniLM provides local embeddings. Open **Available** to install a supported engine. **Engine settings** controls the speech defaults. Some engines download weights on first use.
- **Workspace → Voices** manages private reference recordings. Use **Test voice** to open a compatible installed engine. **Workspace → Saved outputs** keeps speech previews and transcripts for this account. Playback and downloads require a signed-in session.
- **Playground** has separate tabs for model requests, speech, transcription and decisions. Speech and transcription save by default. Clear **Save in Workspace** to keep only the current preview. Use **Tasks** to check progress after navigating away.
- **Cloud routing → Build combined model** maps one name to several endpoints. Bind both image operations. Choose the attachment rule under image options. A generation request with an actual attached image can use the edit route. A description of a picture alone cannot supply an edit reference. Choose the required-source policy to reject missing images before a paid submission.
- **Admin → Settings** loads automatically. **Admin → Image presets** controls image resizing and metadata. Select the preset in your combined image model.

## Restart behavior

Starting Edge TTS or Faster Whisper marks that installed engine to resume with the router. Stop keeps it off through the next restart. Turning off local audio suppresses automatic startup. No additional system service is created. The manager checks process ownership before reusing or stopping an engine. If an optional engine cannot start, the rest of the router remains available.

## Decisions

Use the Playground rule builder to try deterministic choices or check endpoint compatibility. The built-in model is tank-decisions. Clients use POST /v1/decisions or /api/v1/decisions with a router key. For a named alias, bind Decisions to Tank rules in the combined model editor. The alias selects the engine. Rules are supplied in each request. They are evaluated in order using case-insensitive contains, equals or starts-with comparisons. A default is required. The compatibility check is also applied when saving model bindings. No LLM or remote provider is needed for these checks.

## Cloud discovery and assignment (r5.18)

In Workspace, select the account/user to manage. Under Provider accounts, choose OpenAI-compatible cloud, enter an API base URL (including its API prefix, normally /v1), enter the upstream key, and save. Click Select models on that account, search/check models, choose each capability and public model name, then Add selected models. The selected user calls the renamed models with their Tank API key at /v1 or /api/v1. Model lists are account scoped; each key sees only the models granted to it within that account. Endpoint suffixes follow the selected capability; advanced model settings can override the upstream path, parameters and streaming policy. Secrets remain on Tank and are not sent to clients.

## Managed LocalAI and repaired audio (r5.17)

Open Local inference as the system admin. LocalAI install/verify, start, stop, boot and uninstall controls run as background jobs, with progress and logs in the top task indicator. Use Install model for an explicit LocalAI gallery model ID, Refresh models after completion, then choose an installed model, capability and public name to add it to Tank. Saved profiles can be selected in named user routers. The Processes button opens managed runtime stop controls. Edge TTS and Whisper installation controls are in Local inference alongside the other engines. The shared LocalAI web UI is disabled and it binds to loopback with a generated internal credential. Runtime and model downloads are not embedded in the ZIP.

## Generic OpenAI-compatible cloud accounts (r5.8)

Create a Cloud provider account, enter its endpoint URL and API key, then save model profiles for the capabilities it supports. For Abliteration, use https://api.abliteration.ai/v1; it is an upstream LLM endpoint, not a dedicated image/video provider. The router's named model aliases can combine saved profiles and optionally ask the configured internal model to select among the account owner's routes. See Settings for aspect-ratio-only default prompt extraction and system-wide rewrite guidance.

## ImageRouter.io (r5.6)

Add an ImageRouter.io provider account in the control panel and use the built-in `imagerouter` provider. Its OpenAI-compatible base URL is `https://api.imagerouter.io/v1/openai`; the provider slug routes chat, Responses, image generation/edit, and video generation. To refresh the provider-scoped model list, call `GET /imagerouter/v1/models` with the ImageRouter API key as a Bearer token. The model list is fetched from `/v3/models` and classified using the reported input/output modalities.

## Agent setup links (r5.5)

In Agent access → Connect an agent, choose Read-only or Full access and generate a private Markdown link. The link follows the selected key lifetime. Its Markdown document provides the API/MCP endpoints and a separate JSON credential download that succeeds once. Store that key in the MCP client’s protected credential store. The key appears in API key management and can be revoked there or from Agent access; creation, download, and revocation are audit logged. Do not share the link or credential file.

# 4My Model Router v15.6.3

## Generic cloud and user routes (r5.16)

Use **Provider accounts → OpenAI-compatible cloud** to set any compatible service's API base URL and key. Add model profiles to map provider model names and standard capabilities; leave the endpoint path blank for the standard URI or override it per model. This same route handles remote LLM, vision, embeddings, audio, and media profiles without an engine-specific provider module.

A user's regular `/v1` and `/api/v1` model lists include that user's saved profiles and named model-router aliases. `/api/<username>/v1` is the private selected-model route: it requires that user's Tank key, checks the URL username, and lists only enabled aliases selected in that user's router tree. Its voice catalog is `/api/<username>/v1/audio/voices`; provider-slug voice catalogs remain scoped to one engine.

Local speech stays on the built-in engines. Remote TTS/STT profiles use the generic provider account and model-profile flow; there is no second audio-only endpoint/key configuration. The current Trixie host still has separate audio and CPU embedding workers; this release does not claim that `vllm.cpp` has been installed.

Current release: **v15.6.3-r5.20.1**. Build tag: 15.6.3-r5.20.1. Start with [AUDIO-CLIENT-GUIDE.md](AUDIO-CLIENT-GUIDE.md).

v15.6.3 retains the Trixie interface, saved model profiles, and configured
image-delivery behavior. It disables the false-positive completed-edit guard
by default while preserving in-flight duplicate protection. See
[RELEASE-v15.6.3.md](RELEASE-v15.6.3.md).

Current v15.55.2 geometry uses the requested aspect ratio and the client's
width/height as strict per-edge ceilings, with 1/16 headroom. Source dimensions
and megapixels are factual metadata only; they never cap the output. For 9:16,
4096x4096 resolves to 2160x3840, 8192x8192 to 4320x7680, and 16384x16384 to
8640x15360. edge_lock=0 opts into the historical square pixel-area budget
instead. Explicit megapixel/resolution controls and provider size tiers keep
their own semantics; provider rejection still triggers bounded retries.
For retained image URLs that have an internal host, v15.45 resolves the image
from the encrypted Tank media store and rebuilds public links using forwarded
reverse-proxy origin data plus the provider slug. See [RELEASE-v15.45.md](RELEASE-v15.45.md).
The sections below also document earlier compatible behavior.

Release `v15.30-agent-router`: see [UPGRADE-v15.30.md](UPGRADE-v15.30.md) and
[AGENT_API.md](AGENT_API.md). Explicit provider:model calls no longer need prior
catalog discovery. External agents can manage authorized providers, model
bindings, payload parameters and provider modules through the authenticated API.

Tank v15 is a self-hosted OpenAI-compatible router for image, audio, text,
embedding, and video-capable providers. It keeps provider credentials behind
per-user router keys, exposes model discovery through `/v1/models`, and includes
a browser control console for users, administrators, and read-only viewers.

Core version: 15.6.3-r5.20.1  
Control plane: control-v15.6.3-r5.20.1  
Dashboard: `15.6.3-r5.20.1`

v15.25 adds the bounded `skill_params` request envelope for model-aware
provider fields, aspect-ratio hints, and IMB mode. Prompt `--{...}` remains the
absolute final provider overlay; `--{{...}}` remains the intentional pure
payload mode. Spaced or speech-transcribed dash forms are normalized before
JSON extraction without shortening the creative prompt.

v15.26 adds encrypted inline-retained image previews to the authenticated
request log, including direct-provider requests on a single-account install.

v15.24 makes natural output-frame language a real geometry control: phrases
such as “Widescreen 16:9” override source-image orientation while the complete
prompt remains intact. IMB is now `auto` by default, with `--imb on` and
`--imb off` request controls; `auto` emits the factual Markdown block only
when source and target geometry differ.

v15.17 turns the Playground into a draft route builder. It can select image,
audio, video, chat, responses, completions, or embeddings; choose a provider
account and provider model; edit the OpenAI endpoint, image/file field, query
controls, provider parameters, and request JSON; then run the unsaved route
through the same provider adapter used by the client. A draft remains private
until it is saved as a model profile.

v15.15 adds a dedicated authenticated cloud relay at `/cloud/v1` (with the
same routes also available at `/proxy/v1`). It uses saved model profiles to
route OpenAI-compatible images, audio, text, embeddings, and video calls to
different providers. The relay rewrites the provider URI and model/image
fields, preserves provider parameters, strips proxy-only controls, and can
run in automatic, synchronous-polling, or asynchronous-accepted mode.
`?proxy_mode=sync`, `?proxy_mode=async`, `?sync=true`, and `?async=true` are
one-request overrides; a saved profile can set `proxy_mode` for a default.

Successful direct provider calls now create one stable automatic route per
provider/model/capability. Later successful calls reuse that first working
recipe instead of creating another public model. Administrators can still
create additional profiles or edit the saved one from the console.

v15.14 adds a seven-day API-request ledger beside the existing audit events.
The Audit panel has separate login, API-request, and other-event tabs with
success/failure filters, timestamps, user agent, status code, model/provider,
duration, and client IP. Router keys are retired after 60 days without use;
the admin user list marks accounts whose last activity is older than 90 days.

The opt-in image switch now retains encrypted image bytes whether the result
arrived from the provider or the client as base64 or as a URL. It remains off
by default and keeps the existing 30-day artifact limit. The Playground is
available from the signed-in console for every saved capability profile, not
only image profiles.

v15.13 retains v15.12.3 public-schema authority and adds a route-backed
Playground plus encrypted, opt-in image artifact retention. The Playground
uses the selected saved profile through the same authenticated `/v1` handler
as an external client; it does not expose provider credentials to the browser.

v15.12.3 treats the public per-model schema as the first-run authority for
Replicate and WaveSpeed. A stale authenticated schema record cannot suppress a
fresh public schema fetch. For Replicate, it loads an unpinned model's schema from
`<model>/api/schema`, parses the embedded dereferenced OpenAPI Input schema, and
caches its declared fields, enums, source URL, and published schema version.
Version-pinned calls and public-page failures use the authenticated Replicate API
schema instead.

v15.12 records a separate sanitized transport ledger for every router-key image
run: `provider -> proxy` request/response and `proxy -> client` response. The
per-account image switch remains opt-in and controls only retention of actual
image bytes. Both the transport record and opted-in files expire after 30 days.
The profile editor now shows the two hops separately, supports a linked client
return preference, and documents the matching URI controls. WaveSpeed sync
mode remains off unless explicitly supplied as a model/provider parameter.

v15.11 adds an explicit **Add provider account** action where the model-profile
form is blocked, and profile controls for client return order plus provider
input/output transport. `auto` leaves transport selection to the provider
adapter and its schema; explicit profile values are retained as query controls.
Each account can opt in to retain completed router-key image files and
sanitized provider/client payload details for 30 days. Provider credentials and
inline base64 are never stored in the readable detail record.

v15.10 keeps the schema cache in the dashboard database as the first-run
provider capability record, preserves query image-key edit detection, and
restores client-directed image returns. `response_format=b64_json` emits
`b64_json` first with a proxy URL fallback; `response_format=url` emits the
URL first with `b64_json` fallback. If a completed provider URL cannot be
downloaded locally, that URL is returned rather than discarding the paid result.

`start.sh` now invokes the supervisor, which synchronizes `requirements.txt`
once before it starts the proxy. Set `TANK_PIP_SYNC=0` to disable dependency
updates, or `TANK_PIP_SYNC_STRICT=1` to fail startup when the update cannot
complete.

Image requests are independent provider submissions: every new HTTP request
creates a new result, even when its prompt, source image, model, and API key
match another request. The router does not reuse or coalesce results across
requests. A per-account rate limit defaults to 8 image requests per 300 seconds;
change the limit in Administration settings, or set it to 0 to disable it.

Replicate prompt lengths are checked against the model schema before
submission instead of wasting provider retries.

v15.05 allows NSFW output by default and translates that policy only at each
provider handoff. Use `?safety=on`, `?moderation=on`, or `?nsfw=off` to opt into
provider filtering for a request. WaveSpeed safety fields are emitted only when
the fetched model schema advertises one; unsupported controls are not guessed.

v15.04 bridges model-specific OpenWebUI Additional Parameters from successful
image generations into later image edits for the same provider and model. A
symbolic setting such as Seedream 5 Pro `size: "2K"` remains a provider value,
uses a 2048-square internal pixel budget for aspect math, and is never promoted
to a global 4K default. Current request, URI, and prompt overrides retain their
existing precedence.

v15.03 schema-verifies explicit Replicate image keys from both query controls
and model prefixes before any paid submission. Provider moderation failures are
returned to clients as `content_moderation_error` instead of a generic 502.

v15.02 keeps the v15.01 authenticated, body-bearing `GET` image-edit fix and
adds a top-tabbed console, modal sign-in, light/dark themes, an eight-character
password minimum, and password-confirmed router-key access. Existing hash-only
keys continue to authenticate but must be replaced once before they can be
displayed from the console.

v15.01 accepts authenticated, body-bearing `GET` requests on image-edit
endpoints and routes them through the same edit pipeline as `POST`. This fixes
clients whose API key and payload reached v15.00 but were rejected with HTTP
405 before request parsing. Empty GET requests remain read-only capability
probes and never call a provider. Raw capture records the actual GET body, and
multipart upload handles are closed immediately after extraction.

## Start

Python 3.10 or newer and `pip` are required. Git is required only when the
OpenAI Edge TTS service is installed from the console. Some minimal
Debian/Ubuntu images ship Python without `pip`; install the host prerequisite
once with `apt-get update && apt-get install -y python3-pip python3-venv`.
The launcher tries `ensurepip` first and stops with that command instead of
entering a restart loop when the host package is unavailable.

Linux or WSL, with UI-controlled core restart enabled:

```bash
chmod +x start.sh
./start.sh
```

For a bind-mounted Docker directory, use the separate launcher so the
container does not depend on the mount preserving executable permissions:

```bash
sh /app/start-docker.sh
```

That launcher defaults to port `7556` so it does not collide with Open WebUI
on `7555`, synchronizes Python requirements at startup, and preserves the
existing supervisor behavior. Set `PORT` to choose another port. Set
`TANK_INSTALL_NANO=1` only for a root Debian-based container when `nano` must
be installed through `apt`.

`start.sh` creates and uses a local `.venv` by default, so the proxy does not
install packages into the operating system Python. Set `TANK_VENV_DIR` to use
another environment path, or set `TANK_USE_VENV=0` only when the selected
system interpreter already has `pip` and the declared dependencies.

Windows:

```powershell
python launcher.py
```

Direct launch without the supervisor:

```text
python image.py
```

The direct launch still provides the full UI and API, but the UI's **Restart
core** command is unavailable. Provider modules and web assets continue to hot
reload.

The default port is `7555`. The built-in runner opens IPv4 and IPv6 listeners
and logs both addresses. Existing service definitions can continue using the
import target `image:app`.

Missing core Python packages are installed on startup by default. The
supervisor also upgrades declared packages once per supervisor start. Set
`TANK_AUTO_INSTALL=0` to disable core self-install, `TANK_PIP_SYNC=0` to skip
the launcher update, or install `requirements.txt` yourself.

Hugging Face Spaces example:

```text
PORT=7860
python image.py
```

## First Run

Open `http://HOST:7555/`. On a new install, choose the first administrator's
username and password. No bootstrap token is needed. The router key can later
be displayed by the signed-in owner after password confirmation.

For unattended deployment, set `TANK_ADMIN_PASSWORD`. Optional related values
are `TANK_ADMIN_USERNAME` and `TANK_ADMIN_DISPLAY_NAME`.
An environment-created router key is written once
to `tank.v15.initial-admin.txt`.

Passwords use scrypt. Router keys retain a SHA-256 authentication hash and an
encrypted recovery copy so the owner can display the key after confirming the
account password. Keys migrated from v15.00/v15.01 remain hash-only and must be
replaced once before they can be displayed. Provider credentials and the
optional internal-LLM credential use the same local encryption key in
`tank.v15.encryption.key`. Back up the database and that encryption key
together.

## Roles

- `admin`: manages users, provider definitions, local engines, modules, audit
  history, internal-LLM settings, and any selected user's routing records.
- `user`: manages only their own provider accounts, model profiles, router key,
  and readable logs.
- `viewer`: can inspect only their own status, profiles, keys, and logs. All
  mutation controls and mutation API calls are blocked.

Only an administrator creates accounts. Every new account receives a random
router key. Reveal and replacement actions require password confirmation; a
replacement immediately retires the previous key.

## Build A Routed Model

1. Sign in and add a **Provider account**. The upstream key is encrypted before
   it is stored.
2. Add a **Model profile** for that account.
3. Give it a stable public model ID, such as
   `wavespeed:black-forest-labs/flux-2-klein-9b-edit`.
4. Select its capability, provider model, optional endpoint, edit image key,
   fixed query controls, and fixed provider parameters.
5. Configure the client with `http://HOST:7555/v1`, the Tank router key, and the
   public model ID.

Authenticated discovery returns only that account's enabled profiles:

```bash
curl http://HOST:7555/v1/models \
  -H "Authorization: Bearer tank_sk_REPLACE_ME"
```

Provider/model/capability combinations are saved separately. A creation
profile never inherits an edit-only image key or edit-only parameters.


## Text routing, context and vision

A saved Tank model ID is the client-facing identity. Text profiles can serve
Chat Completions, Responses, or legacy Completions. When a request uses a
different one of those three interfaces from the saved provider capability, the
router maps request and response envelopes and wraps a non-streaming provider
reply as an SSE stream when the client requested streaming. The response keeps
the saved Tank model ID. Provider-specific fields stay in the profile JSON
configuration.

Optional per-profile controls are available in Workspace → Model profiles:

- **Vision fallback model ID** routes requests with image content to a second
  saved vision profile while retaining the caller's Tank model ID.
- **Context history limit** keeps system/developer instructions and the newest
  selected number of messages; it drops older turns without rewriting content.
- **Deterministic text cache** is off by default. When enabled it caches only
  non-streaming text requests explicitly using temperature 0, with no tools or
  image input. Cache keys are isolated by account and saved profile.

The Models & routing page exposes local audio engines, the local embedding model,
and cloud routes together. Local model execution can remain lazy; engine setup
and state are controlled from the local engine panel without exposing worker
ports in client configuration.

## OpenAI-Compatible Routes

Global routed endpoints use a Tank key and a saved model profile:

```text
GET  /v1/models
GET  /v1/models/{model_id}
POST /v1/images/generations
POST /v1/images/edits
POST /v1/audio/speech
POST /v1/audio/transcriptions
POST /v1/audio/translations
POST /v1/chat/completions
POST /v1/responses
POST /v1/completions
POST /v1/embeddings
POST /v1/videos/generations
```

The cloud router uses the same OpenAI paths beneath a dedicated base URL:

```text
GET  /cloud/v1/models
GET  /cloud/v1/models/{model_id}
POST /cloud/v1/images/generations
POST /cloud/v1/images/edits
POST /cloud/v1/audio/speech
POST /cloud/v1/audio/transcriptions
POST /cloud/v1/audio/translations
POST /cloud/v1/chat/completions
POST /cloud/v1/responses
POST /cloud/v1/completions
POST /cloud/v1/embeddings
POST /cloud/v1/videos/generations
```

Use the Tank router key for the cloud router. A saved edit profile's Image key
rewrites common OpenAI fields such as `images`, `image`, `image_input`, and
`input_image` to the provider field. The first working profile can be selected
from `/cloud/v1/models`; extra provider/model variants remain administrator
profiles rather than being created by every request.

For asynchronous providers, automatic mode polls a returned `Location`,
`status_url`, `poll_url`, `urls.get`, or configured `proxy_poll_path` until a
terminal result. Use `proxy_mode=async` when the client should receive the
provider's accepted task immediately. A profile may also set these query
controls in its Query controls JSON:

```json
{
  "proxy_mode": "sync",
  "proxy_poll_path": "/tasks/{id}",
  "proxy_poll_interval": 2,
  "proxy_poll_timeout": 900
}
```

Direct BYOK routes remain available for existing clients:

```text
/{provider}/v1/...
```

Built-in provider slugs are `wavespeed`, `replicate`, `venice`, and
`huggingface`. Local profiles use `local-edge-tts` and `local-whisper`.

If a source image reaches `/v1/images/generations`, Tank locks the request to
edit intent before provider submission. An edit without a source image fails
locally. It is never changed into a separately billed text-to-image request.

## Image Geometry Contract

PIL reads the first uploaded image only to select the nearest standard aspect
ratio. Source pixel dimensions and megapixels are metadata, not output-size
inputs. --ar or an image-reference aspect selection overrides the inferred
ratio. Client width and height are strict edge ceilings by default, with 1/16
headroom to stay below provider boundaries.

For a 9:16 target, the default results are 4096x4096 -> 2160x3840,
8192x8192 -> 4320x7680, and 16384x16384 -> 8640x15360.

edge_lock=0 opts into the legacy pixel-area budget; explicit --mp,
resolution, and provider size-tier controls remain authoritative.
The normal first provider attempt carries `size`, `width`, `height`, and
`aspect_ratio`. Unsupported fields are removed only after a concrete
pre-acceptance provider validation error. A provider task that was already
accepted is polled or returned; it is never resubmitted as a new paid task.

When the client sends no usable size, edits retain native match-input behavior.
The proxy does not invent a target from a provider/model name or source pixel
area; supply client dimensions or an explicit size override to request output
geometry.

Image prompt controls:

```text
--ar 9:16
--ar @image2
--mp 4
--match
--exif {"device":"iPhone 15","aperture":"f/1.6"}
```

`--match` disables provider geometry. `--ar @imageN` selects the standard aspect
detected from that uploaded image. Malformed controls fail before a paid call.

Normal edits receive factual IMB Markdown with all uploaded image tags and the
calculated target. Pure mode and match mode suppress automatic geometry
injection.

## Provider Payload Controls

A single-brace block is a final provider-field overlay. It keeps the normal
OpenAI ingest, image handling, geometry, route query controls, and provider
translation, then applies the explicit values last:

```text
--{"output_megapixels":4,"output_format":"png"}
```

A double-brace block is a pure provider payload. It keeps only routing,
authentication, the cleaned prompt, attached images, and the exact supplied
JSON fields. Automatic geometry, defaults, IMB, client extras, query provider
parameters, and schema rewriting are disabled:

```text
--{{"aspect_ratio":"9:16","output_megapixels":4}}
```

Do not combine single- and double-brace blocks. Invalid JSON fails loudly and
is returned as an OpenAI-shaped Markdown error.

## Query Controls

The public console contains the live searchable reference and examples. Core
controls include:

```text
image_key=input_image
provider_input=auto|b64|url
provider_output=auto|b64|url
image_ack=required|strict|off
ret=b64|url|both
fmt=webp|png|jpeg
q=1..100
passthrough=0|1
geom=on|off
sizeset=resolution:1k
edge_lock=0|1
single=0|1
```

Arbitrary typed provider values are accepted without a predeclared key:

```text
provider.go_fast=true
edit.strength=0.65
create.output_megapixels=4
```

`edit.*` is sent only to edits. `create.*` is sent only to generations.
Booleans, numbers, null, arrays, and objects are parsed as JSON values when
valid. Successful fixed combinations belong in a model profile so clients do
not need to rebuild the query string on every request.

## Output Handling

Tank accepts provider URL, base64, binary, and mixed result shapes without
guessing one transport in advance. The return normalizer preserves both
channels when permitted: `response_format=b64_json` puts `b64_json` first and
the proxy URL second; `response_format=url` puts the URL first and `b64_json`
second. A completed provider URL remains a usable URL fallback when local
download/conversion fails.

Provider output is requested in the highest lossless-supported format first.
The proxy return default is WebP, followed by PNG and JPEG fallback. Use
`?passthrough=1` to retain the provider result unchanged, or `?fmt=png` to select
the client format explicitly.

Input images are not resized or recompressed before provider transport.

## Local Audio

The **Local engines** admin panel installs, configures, starts, stops, checks,
and tails logs for two isolated services.

### Faster Whisper

The bundled OpenAI-compatible service exposes:

```text
GET  /v1/models
POST /v1/audio/transcriptions
POST /v1/audio/translations
```

Default settings are `small.en`, CPU, `int8`, and port `5051`. Change these in
the service configuration before starting it. The model is downloaded by
`faster-whisper` on first use.

### OpenAI Edge TTS

The fixed installer clones
`https://github.com/travisvn/openai-edge-tts` into an isolated runtime folder
and exposes its OpenAI-compatible speech route on port `5050` by default.
Review that project's GPL-3.0 license and usage terms before redistribution or
commercial deployment.

Heavy local audio dependencies are intentionally installed only when an admin
presses **Install**. They are not silently downloaded during every proxy start.

## Modules And Hot Reload

`image.py` is the stable `image:app` loader. Shared behavior lives in numbered
files under `tank_modules/`; built-in provider translation lives under
`providers/`.

The admin module editor is constrained to:

```text
providers/custom/
extensions/
```

Python files are syntax-checked, writes are atomic, replaced/deleted files are
backed up under `runtime/module-backups/`, and paths cannot escape those roots.
Python files in both managed areas, including nested files, are detected and
hot-loaded before the next provider request.

A custom image provider registers one caller:

```python
def run_example_caller(plan):
    # Translate plan to the upstream request and return its raw result.
    ...

register_provider_driver("example", image_caller=run_example_caller)
```

Create a matching provider definition with slug `example` and driver `custom`.
The shared core remains responsible for OpenAI ingest, prompt controls,
geometry, synchronization, error formatting, and client output normalization.

## Internal LLM Slot

The admin console stores an optional encrypted OpenAI-compatible LLM endpoint,
model, endpoint kind, and constrained system prompt. v15.00 reserves this for
future schema/error assistance; it is not allowed to submit provider tasks or
silently change a working route in this beta.

## Logs And Privacy

Structured request records are searchable by outcome and newest/oldest order.
Users see only records tied to their router-key suffixes; administrators can
inspect all records. Image/base64 bodies and full API keys are excluded from
the readable dashboard records.

`TANK_RAW_V1_CAPTURE=1` stores redacted request-shape JSONL by default.
`TANK_UNREDACTED_CAPTURE=1` is a trusted-machine diagnostic option that writes
credentials and bodies to a separate file and is never exposed by the UI.
Leave it disabled on public systems.

Every response, UI asset, and API route includes no-cache headers so Cloudflare
and reverse proxies do not retain dashboard state, credentials, errors, or
model responses.

## Important Environment Variables

```text
PORT=7555
TANK_BIND_IPV4=0.0.0.0
TANK_BIND_IPV6=::
TANK_UVICORN_WORKERS=1
TANK_PROVIDER_THREAD_WORKERS=8
TANK_ANYIO_THREAD_TOKENS=16
TANK_PROVIDER_HOT_RELOAD=1
TANK_AUTO_INSTALL=1
TANK_SESSION_HOURS=24
TANK_ROUTER_KEY_IDLE_DAYS=60
TANK_STALE_ACCOUNT_DAYS=90
TANK_API_REQUEST_RETENTION_DAYS=7
TANK_COOKIE_SECURE=auto
TANK_CONTROL_DB=/path/to/control.sqlite3
TANK_ENCRYPTION_KEY=base64-fernet-key
TANK_RETURN_FORMAT_NORMALIZER=1
TANK_RETURN_FORMAT_ORDER=webp,png,jpeg
TANK_RETURN_IMAGE_QUALITY=95
TANK_RETURN_WEBP_LOSSLESS=0
TANK_PIP_SYNC=1
TANK_PIP_SYNC_STRICT=0
TANK_PIP_SYNC_TIMEOUT_SECONDS=900
TANK_RAW_V1_CAPTURE=1
TANK_UNREDACTED_CAPTURE=0
```

Keep `TANK_UVICORN_WORKERS=1`. Concurrency for provider calls is handled by the
dedicated provider executor; multiple Uvicorn workers would split in-flight
request locks, memory URL caches, hot-reload state, and local service state.

## Reverse Proxy

Forward the original scheme and client address. Do not cache any Tank route.
The application already emits:

```text
Cache-Control: no-store, no-cache, must-revalidate, max-age=0
Pragma: no-cache
Expires: 0
```

Terminate TLS at the reverse proxy and set `X-Forwarded-Proto: https`. With
`TANK_COOKIE_SECURE=auto`, authenticated UI cookies become Secure on HTTPS.

## Verification

Run the full local suite without installing missing packages during import:

```bash
TANK_AUTO_INSTALL=0 python -m unittest discover -s tests -v
```

The locked tests cover canonical aspect canvases, PIL/`--ar` precedence,
single- and double-brace payload behavior, provider geometry fallback,
credential hashing/encryption, user-scoped profiles, module path confinement,
no-cache responses, router authentication, and multi-app route mounting.


## v15.6.2 clean-state deployment
This package is a fresh experimental instance. It does not contain a database, encryption key, logs, credentials, or generated media. On first startup, create the administrator account in the setup screen. The service can use a new external state directory; never point it at another instance's database or encryption key.

This release includes same-origin /v1 and /api/v1 aliases, prefix-aware routing, a persistent background-task indicator, log-page-only polling, and shared local speech runtime paths so parallel router versions do not create duplicate Whisper/TTS installations. Per-instance user settings and encrypted voice data remain isolated.
