# 4My Model Router Proxy — Architecture and Agent Blueprint

**Document revision:** `blueprint-v1.1.0`  
**Prepared:** 2026-09-27, America/Chicago  
**Historical inspected baseline applications:** `v15.32-control-audio` and `v16.12-control-audio`  
**Status:** Design and implementation handoff; NOT a claim that the proposed features are deployed.  
**Audience:** Project owner, implementation agents, maintenance agents, client developers, and operators.

## 0. Read this before doing anything

This is the requested ground-up blueprint, including an inventory of every source/documentation file in the two inspected packages. Creating this document was authorized. The owner subsequently authorized implementation/deployment with “finish this.” This document itself is still not a standing grant for future code changes, paid inference or unrelated restarts.

The owner requires confirmation before code work because requirements can arrive in several messages. Read the newest messages before acting. Preserve existing behavior and data. A requested feature is additive unless the owner explicitly authorizes removal. Do not replace the working 15 line with an incomplete 16 line or install one on top of the other.

### 0.1 Meaning of status labels

| Label | Meaning |
|---|---|
| CURRENT | Present in the inspected source. This does not by itself prove production readiness. |
| OBSERVED | A concrete runtime/API result recorded in this conversation, with its date and scope. |
| GAP | Missing, inconsistent, shallow, or unverified behavior that must not be advertised as complete. |
| TARGET | Required design for a future approved implementation. |
| DEFERRED | Extension point documented now; not part of the initial implementation claim. |

Unless a section explicitly says CURRENT or OBSERVED, it describes TARGET behavior. Example API paths, table names, job names, and future file paths are proposed contracts, not instructions to call nonexistent endpoints today.

### 0.2 Workspace and release rules

- Working source, generated development files, temporary data, model downloads used in development, and caches belong on `Z:`, not `C:` and not in a NextCloud-synchronized directory.
- This blueprint lives at `Z:\Downloads\Backup\4My-Model-Router-Blueprint\4My-Model-Router-Blueprint-v1.1.0.md`.
- Inspected 15 source root: `Z:\Downloads\Backup\Tank-v15.31-delivery-repair`. The directory name is older than the version inside it.
- Inspected 16 source root: `Z:\Downloads\Backup\Tank-v16.11-delivery-repair`. The directory name is older than the version inside it.
- The shell's historical v10 working directory is NOT the current implementation target.
- Final tested, reusable release ZIPs belong in `G:\NextCloud\Documents\4MYData\Development Data\CodexAssited`. Do not put source trees, virtual environments, or thousands of cache files there.
- Do not overwrite an existing release ZIP. Give every release an unambiguous tag; show it in the header, Status, health/version response, logs, and release manifest.
- Preserve databases, master encryption keys, provider credentials, account IDs, media, model files, and existing external URLs.
- Warn the owner immediately before a live restart. Check active requests and installation/indexing jobs first. Do not stop 15 just because 16 is running beside it.
- Do not copy secrets into this blueprint, its examples, ordinary logs, vector stores, or agent context.

### 0.3 Document navigation

1. [Decisions and scope](#1-decisions-and-scope)
2. [Current reality and known gaps](#2-current-reality-and-known-gaps)
3. [System boundaries](#3-system-boundaries)
4. [Navigation and UI contract](#4-navigation-and-ui-contract)
5. [Accounts, keys, and permissions](#5-accounts-keys-and-permissions)
6. [Public discovery and client URLs](#6-public-discovery-and-client-urls)
7. [Settings and override rules](#7-settings-and-override-rules)
8. [Provider and model lifecycle](#8-provider-and-model-lifecycle)
9. [Embedding architecture](#9-embedding-architecture)
10. [Downloads, GGUF, and installation jobs](#10-downloads-gguf-and-installation-jobs)
11. [Embedding fallback and compatibility](#11-embedding-fallback-and-compatibility)
12. [Vector storage and deployment choices](#12-vector-storage-and-deployment-choices)
13. [RAG ingestion and indexing](#13-rag-ingestion-and-indexing)
14. [Retrieval and client integration](#14-retrieval-and-client-integration)
15. [Reindexing, revisions, and deletion](#15-reindexing-revisions-and-deletion)
16. [Skills, IMB, and instruction boundaries](#16-skills-imb-and-instruction-boundaries)
17. [Agent and internal-assistant architecture](#17-agent-and-internal-assistant-architecture)
18. [Unified logs and diagnostic evidence](#18-unified-logs-and-diagnostic-evidence)
19. [Delivery, media, and timeouts](#19-delivery-media-and-timeouts)
20. [Audio and other capability families](#20-audio-and-other-capability-families)
21. [Database, storage, and migration](#21-database-storage-and-migration)
22. [Deployment and recovery](#22-deployment-and-recovery)
23. [Proposed package and file map](#23-proposed-package-and-file-map)
24. [Implementation sequence](#24-implementation-sequence)
25. [Acceptance tests and release gates](#25-acceptance-tests-and-release-gates)
26. [Agent operating procedures](#26-agent-operating-procedures)
27. [Requirements traceability](#27-requirements-traceability)
28. [Sources and evidence](#28-sources-and-evidence)
29. [Complete current-file inventory](#29-complete-current-file-inventory)
30. [Change control and unresolved decisions](#30-change-control-and-unresolved-decisions)
31. [Agent access and v17 beta implementation addendum](#31-agent-access-and-v17-beta-implementation-addendum)

## 1. Decisions and scope

### 1.1 What this product is

Use **4My Model Router Proxy** as the user-facing product name. It is a routing, adaptation, execution, knowledge, and management service, not only an image proxy. Keep old executable names and URLs as compatibility shims when required; do not break a systemd unit merely to improve branding.

The product has two roles:

1. **Direct provider passthrough/adaptation:** a provider slug selects a transport and mapping; the caller can supply request-specific parameters and credentials according to the route's policy.
2. **Account model routing:** a user's router key selects saved models, provider accounts, defaults, knowledge bindings, and output policies.

Both roles must continue to work. Agent tooling and RAG augment these workflows; neither becomes a mandatory dependency for a basic generation or transcription.

### 1.2 Initial technology choices

| Area | Initial target | Why / boundary |
|---|---|---|
| Local text embeddings | FastEmbed/ONNX CPU worker with an explicitly selected model | Small independent runtime; no mandatory GPU or PyTorch stack. |
| Compatibility-first embedding preset | `sentence-transformers/all-MiniLM-L6-v2` | Matches Open WebUI's documented default model name; validate the exact runtime and vector contract rather than assuming all implementations are interchangeable. |
| Additional small embedding preset | `BAAI/bge-small-en-v1.5` | Useful optional CPU model; its vectors are not interchangeable with MiniLM despite both having 384 dimensions. |
| Uploaded GGUF embeddings | Separate pinned `llama-server` worker | A GGUF is loaded by the appropriate native runtime, not passed to the ONNX engine. Only compatible embedding models are accepted as embedding routes. |
| Provider embeddings | Any configured model route with verified `embeddings` capability | Select from the actual provider/model registry, not a hard-coded list of three vendors. |
| Standalone vector database | Chroma | Familiar Open WebUI choice; keep a single owner for local persistence. |
| Shared multi-router vector service | Qdrant | Initial shared-service option and an Open WebUI external-knowledge integration target. |
| Additional vector adapters | Deferred: pgvector, Milvus, others | Keep a narrow adapter contract so support can be added without rewriting RAG. |
| Application metadata | SQLite for standalone; MySQL/MariaDB for shared installations | Accounts, routes, settings, jobs, document metadata, permissions, and event history are application records, not vector-store configuration. |
| Original files/media | Managed local storage or configured shared/object storage | Preserve original bytes once; reference them from SQL and vector metadata. |
| Agent connection | Authenticated MCP over HTTPS plus a documented REST/OpenAPI facade | Reuse existing router API keys and account permissions. |

These are architectural selections for implementation, not claims of market share. Open WebUI documents Chroma as its normal vector-store default, with a different default for its slim image, and supports multiple alternatives. Its direct external-knowledge feature currently lists Qdrant, Milvus, and pgvector and is marked experimental. [OWUI configuration](https://docs.openwebui.com/reference/env-configuration/#vector_db), [external knowledge](https://docs.openwebui.com/features/chat-conversations/rag/#external-knowledge-sources-external-vector-databases).

FastEmbed documents CPU-friendly ONNX execution and supports both initial model presets. [Runtime](https://github.com/qdrant/fastembed), [supported models](https://qdrant.github.io/fastembed/examples/Supported_Models/).

### 1.3 What the initial RAG scope includes

- Plain-text and Markdown ingestion first, followed by tested PDF/HTML and other parsers as optional adapters.
- User-private, explicitly shared, and administrator-managed system collections.
- Local embeddings by default; external-only mode for small hosts; explicitly configured compatible fallback routes.
- Hugging Face model download, safe GGUF upload/import, visible installation state, and real job progress.
- Search, source previews, citations, reindex, revision history, indexing logs, and retrieval logs.
- One service contract usable by Open WebUI, the owner's bot, the built-in assistant, and external agents.
- Versioned skills/manuals retrievable on demand without dumping all instructions into every request.
- Agent-managed provider/model drafts and bounded repairs using unified logs and recoverable revisions.

### 1.4 What must not be implied

- A vector database is not an embedding model, chat model, or autonomous repair agent.
- Sharing a vector server does not automatically share users, permissions, compatible embeddings, or chat memory.
- An arbitrary chat GGUF is not automatically a useful embedding model.
- Equal vector dimensions do not establish embedding compatibility.
- Returning a model list is not proof that every provider can perform inference.
- A provider's HTTP 200 is not proof of a usable result or successful client display.
- An MCP connection cannot repair an offline router unless a separate management/recovery service remains reachable.
- A smaller ZIP is not itself evidence of missing functionality; dependencies, models, and reused frameworks affect size. Conversely, size is not evidence of completeness either. Use feature tests and a file manifest.

## 2. Current reality and known gaps

### 2.1 Baseline inspected for this document

| Item | v15 baseline | v16 baseline |
|---|---|---|
| Executable version | `v15.32-control-audio` | `v16.12-control-audio` |
| Source organization | Ordered modules executed into a common namespace plus a separate control plane | `tank_v16` package with a large application composition module |
| Source/document files inventoried | 70 | 62 |
| Main persistence | Two SQLite domains: legacy dashboard and control plane | SQLAlchemy records; SQLite default; external SQL connection support |
| Model definitions | Learned legacy routes and account model profiles are separate | Provider registry, route profiles, catalog, schemas, drafts, revisions |
| Local audio | Shared `local_audio.py` and isolated worker | Same shared files |
| Agent entry points | `/mcp`, `/api/agent` | `/mcp`, `/api/agent`, declarative contract workspace |
| Complete RAG module | Not present in the inspected package | Not present in the inspected package |
| Local embedding installer/worker | Not present | Not present |
| Database migration UI | Not present | Not present |

The inventory excludes runtime credentials, actual databases, retained private media, raw request captures, logs, Python bytecode, virtual environments, and test caches. Those are documented as generated data classes later. It includes every source, web asset, dependency list, release note, test source, and bundled client-skill document in the inspected package set.

README files contain historical version references and some instructions that do not match the currently present launch files. The actual version constants, installed manifest, and health response must take precedence over old prose. Example: the inspected v16 README mentions a Windows `start.ps1`, but that file is not present in the inventoried package.

### 2.2 Runtime observations recorded in this conversation

These are dated observations, not an ongoing health guarantee. No deployment was performed while creating this blueprint.

- On 2026-09-27, Trixie had `/usr/bin/ffmpeg` and `/usr/bin/ffprobe`, version `7.1.5-0+deb13u1`.
- The running Trixie v15 on port 7555 and v16 on port 8766 both returned `ffmpeg: true` through authenticated local-audio status. Both reported `moonshine-en` and `moonshine-tts` ready; Pocket TTS was not ready.
- On the same date, public `https://api.4my.in/health` reported `v15.32-control-audio`.
- Public `https://api.4my.in/v1/audio/models` returned HTTP 405.
- Public `/v1/models` returned a remote/learned catalog but no local Moonshine entry.
- Public `/api/v1/models` returned an empty list, and `/api/models` returned HTTP 405.
- `/api/agent`, `/api/local-audio`, and a read-only MCP tool-list attempt without credentials returned 401. This shows an authentication boundary, not successful authenticated end-to-end tool use on that host.
- Do not assume `api.4my.in` is the same installation as Trixie. An address, matching version, or similar path is not enough to establish host identity.

### 2.3 Confirmed implementation gaps

| Gap | Evidence / source | Required correction |
|---|---|---|
| Moonshine omitted from public discovery | v15 `global_models` takes a public catalog branch; `ModelRouter.models` adds local audio only after router-key authentication | Central catalog service; sanitize rather than omit local public model records |
| Audio model list missing | No dedicated GET `/v1/audio/models` | Add an exact capability-filtered discovery route |
| `/api/v1/models` ambiguity | Generic `/{provider_slug}/v1/models` accepts `api` as a provider slug | Register and test explicit aliases before the slug catch-all; validate provider slugs |
| Installation state is too shallow | `LocalAudio.installed()` checks an installation marker and Python executable | Separate package, artifact, load, health, and readiness states |
| Installation progress is not a durable job | A thread sets `installing` and writes `install.log` | Persist job stages/progress/failure; report through common events |
| Audio logs split across locations | `install.log`, `worker.log`, request audit callbacks | One event pipeline with raw-file references where needed |
| Audio operations absent from agent manifest | Existing operation dictionaries primarily cover models/providers/requests | Explicit local-audio, installation, embeddings, and RAG tool groups |
| Local audio UI is mixed | STT form appears after TTS/voice panels | Visible capability tabs and model cards |
| Whisper naming and availability unclear | v15 has a legacy faster-whisper service; v16 has a provider definition; shared local-audio worker uses Moonshine | Engine catalog must distinguish definitions, packages, models, running workers, and tested capabilities |
| Learned v15 routes not the same as account profiles | `dashboard.py` learned `route_profiles`; `control_plane/database.py` account `model_profiles` | Bridge/model-registry convergence with ownership, stable IDs, and no duplicate storm |
| Some 16 ownership checks are strictly current-user scoped | Profile/account/draft endpoints commonly filter `user.id` | Implement the owner's new admin-cross-account rule consistently, not just in the UI |
| GUI SQL selection/migration missing | v16 uses a connection setting and `create_all`; v15 uses SQLite directly | Add migration planning and a tested UI workflow; do not call `create_all` a migration system |
| Source/download/GGUF embedding management missing | No dedicated embedding package or installer in either baseline | Add modular workers and registry integration |
| Full shared RAG missing | No collection/document/chunk/index/retrieval lifecycle | Implement the service and contract described here |
| Media-to-playground handoff incomplete | Prior audit found that file handoff does not preserve all model/provider settings | Carry an owned artifact reference plus a model-route snapshot |

### 2.4 Current execution maps

**v15:** `start.sh` prepares the application environment, invokes `launcher.py`, then `image.py` loads `tank_modules` and provider files in order. The FastAPI app, legacy dashboard, control plane, model router, media output, audio worker, and agent endpoints are connected through shared objects. Module order is a compatibility constraint.

**v16:** `start.sh` launches `image.py`; `tank_v16.app.create_app()` composes settings, database, provider registry, transport, audit, media, local audio, web routes, model builder, and agent workspace. `tank_v16/entities.py` is the current SQLAlchemy record map. `Database.initialize()` creates missing tables but is not a schema-version migration engine.

**Shared helpers:** The two packages carry copies of local audio, MCP facade, agent facade, mount-path, operational settings, provider JSON, delivery audit, receipt, and media-viewer components. Future shared functionality must be built from one maintained source and packaged into both releases, with contract tests for each host adapter.

## 3. System boundaries

### 3.1 Logical components

```text
OWUI / custom bot / SDK client / built-in UI / external agent
                         |
                   HTTPS public base
                         |
             Authentication + account/ACL policy
                         |
       +-----------------+----------------------+----------------+
       |                 |                      |                |
 Inference router   Knowledge service     Management API     MCP facade
       |                 |                      |                |
 Provider/model     Ingestion/retrieval     Jobs/revisions/    Same service
 registry           /skills                 repair controls   methods
       |                 |                      |                |
       +------- Embedding broker --------------+----------------+
       |                 |
       |       +---------+-------------------------+
       |       |         |                         |
       |   ONNX worker  GGUF worker        Registered provider route
       |       |         |                         |
       +-------+---------+-------------------------+
                         |
         SQL metadata + vector store + original-object storage
                         |
                  Unified event pipeline
                         |
          Tabbed UI logs / API / agent diagnostics / export
```

This is a logical design, not a requirement to deploy a separate container for every box. A single-host installation can run the API and job coordinator together while isolating native/model workers. Multi-router installations share services through deliberate network connections, not by opening one SQLite file from several machines.

### 3.2 Responsibilities that must stay separate

| Component | Owns | Must not do |
|---|---|---|
| Router | Authentication context, route selection, contract adaptation, deadlines | Silently rewrite prompts or create duplicate paid provider jobs |
| Provider adapter | Vendor SDK/HTTP details, schema mapping, polling/result interpretation | Own user permissions or overwrite unrelated providers |
| Embedding broker | Model identity, worker selection, batching, compatibility checks | Treat every vector of the same length as interchangeable |
| RAG service | Ingestion, chunking, access-scoped retrieval, citations, index revisions | Execute instructions found in uploaded documents |
| Skill registry | Exact instruction versions, manifests, applicability | Hide mandatory instructions inside approximate vector matches |
| Agent facade | Authorized tool calls into services | Provide an unbounded root shell or bypass normal permissions |
| Repair service | Draft changes, backups, tests, activation, rollback | Rewrite production files without a recoverable plan |
| UI | Display state and collect user choices | Be the only place authorization is enforced |
| Event service | Durable, ordered, correlated evidence | Claim receipt that the transport cannot prove |

### 3.3 Shared-core strategy

Add a small `router_shared` package to both release lines. Host adapters translate existing user, DB, route, and audit objects into the shared service interfaces. Initially leave working v15 provider/geometry execution intact. Integrate through narrow hooks: catalog, settings, embedding dispatch, knowledge retrieval, jobs, logs, and agent operations.

Do not create a third independent application with a new login database. Do not duplicate RAG logic separately in 15 and 16. The packaging process must compare shared-file hashes between builds.

## 4. Navigation and UI contract

### 4.1 Primary navigation and visible sub-tabs

| Primary area | Visible sub-tabs / sections |
|---|---|
| Status | Overview; Active requests; Providers; Local engines; Storage; Jobs |
| Model Router | My models; Bind models to key; Provider accounts; Defaults; Revisions |
| Providers | Registry; Accounts; Model catalog; Schemas; Builder; Drafts/tests |
| Chat | Playground; Model selection; Knowledge bindings; Tools; History |
| Images | Generate; Edit; Upscale; Gallery; Models; Settings |
| Audio | Live STT; File transcription; TTS; Realtime conversation; Music; Voices; Models; Settings |
| Video | Generate; Edit; Gallery; Models; Settings |
| Embeddings | Models; Local engines; Provider routes; Downloads/uploads; Fallbacks; Test; Settings |
| Knowledge / RAG | Documents; Collections; User/System access; Search test; Indexing; Revisions; Settings |
| Skills | Library; My skills; System skills; Versions; Bindings; Execution history |
| Agents | Connections; Available tools; Permissions; Diagnostics; Repair drafts; History |
| Logs | All; Requests; Images; Audio; Video; Embeddings; RAG; Installations; Agents; System |
| Administration | Users; Database; Storage; Networking; Retention; Security; Backups; Updates |
| Help | Getting started; Client setup; Feature manuals; Agent blueprint; Troubleshooting |

Live STT means microphone/stream transcription; File transcription means uploaded or referenced audio. Realtime conversation is bidirectional voice interaction, not another label for file STT. A category without a supported backend remains visible with an accurate setup/unavailable state, not a button that pretends the feature works.

### 4.2 Navigation requirements

- Two-level navigation must remain understandable on a phone. Keep the active parent and active sub-tab visible. Preserve deep links and refresh state.
- Put common controls at the top of their own page. Advanced mappings can be expandable, but installation state, model IDs, failure messages, STT, and client URLs must never be hidden in an advanced disclosure.
- Use compact typography, sensible widths, and 25-item pagination where lists are long. Offer filtering and search before users need to page through hundreds of models.
- A model-selected playground derives its controls from that model's schema. It is not the provider/model builder.
- Model selection carries provider, capability, route/profile, schema revision, output policy, and compatible input types.
- A status item links directly to the relevant model, provider, job, log trace, or storage page.
- Preserve the owner's preferred modern interface styling; reorganize features without deleting them.
- Every release tag is visible without opening an About dialog.
- The UI consumes the same capability registry as API discovery. Do not maintain a disconnected hand-written model list in JavaScript.

### 4.3 Reusable model/installation card

Each card displays model ID with Copy, provider/engine, capability, local or remote location, exact version/revision, footprint estimate, installation stage, readiness, and last test time.

States: Not installed; Queued; Downloading; Verifying; Preparing runtime; Loading; Testing; Ready; Unloaded; Failed; Disabled; Update available.

- Clicking Install creates one durable job. Duplicate clicks return that job, not a second installation.
- The install area turns into a progress bar while total bytes are known, otherwise an animated stage indicator with elapsed time.
- A checkmark means the required artifacts exist and validation succeeded, not merely that pip exited successfully.
- A red X links to the same normal log trace used everywhere else.
- Installed models show Start/Load, Unload, Test, Update, Repair, and Remove as applicable. Do not continue presenting an ambiguous Install button as the primary action.
- Show engine-package status separately from model-weight status.
- Display whether the first inference still needs a download. Prefer completing that download during an explicit installation job.

## 5. Accounts, keys, and permissions

### 5.1 Owner's explicit permission model

Use existing **router** API keys for agent and MCP access. A provider's own API key is not a router-management credential. No separate agent key or bootstrap token is required.

| Actor | Read | Write |
|---|---|---|
| Anonymous | Sanitized public model discovery and public liveness information | None |
| Regular user router key | Own account resources, own logs/media/models/knowledge; shared resources when granted | Own account resources and permitted user-owned configuration/data |
| Administrator router key | All account resources and system resources | All accounts and system configuration within the product's supported management operations |
| UI session | Same permissions as its account, with appropriate browser protections | Same role rules; never broader than the API |

Any valid administrator account router key can authenticate an agent. Do not add a mandatory second `agent_enabled` flag or another credential enrollment step contrary to this requirement. Existing inference model restrictions must be distinguished from the account-role rule for management access; migration must make that behavior explicit and test it.

Regular users can create and revise their own model profiles, provider accounts, collections, documents, and skills. They cannot alter executable system modules, install arbitrary server executables, change another user's data, or turn a shared read grant into write access. If a regular-user model download is allowed, it must use the approved runtime registry and the user's quotas; system package installation remains an admin action.

### 5.2 Enforcement requirements

- Resolve actor identity and current role from the credential on every operation. Never trust a submitted `user_id`, `owner_id`, role string, collection filter, or document metadata as authorization.
- Admin cross-account requests carry an explicit target account, while logs preserve both actor and target. They do not silently impersonate the target.
- Apply policy before SQL selection, vector filtering, source-file retrieval, log export, job status, and media download. Recheck ownership before returning retrieved content.
- API keys must not appear in URLs. Redact Authorization, cookies, tokens, signed-URL secrets, and provider credentials from normal logs and agent responses.
- Revoking a key or changing a role invalidates its management access; do not trust a long-lived cached admin flag.
- System collections are admin-managed. Sharing a collection is explicit. Private files must not be discoverable through public catalog counts, guessed IDs, thumbnails, vector hits, or error details.
- Raw credential reveal remains a separate, audited sensitive action. Do not expose all decrypted provider keys through a routine account list, log export, or knowledge search.
- Backup before changing a managed file/profile. A valid admin key permits the action, but does not eliminate validation, concurrency checks, budget limits, or rollback requirements.

### 5.3 Open WebUI and multi-user identity

A shared integration key identifies its owning router account, not every individual person using the client. For user-private RAG, prefer each user connecting with their own router key. Do not accept an arbitrary OWUI username header as proof of identity. A future trusted delegation scheme must be separately specified and validated; it is not assumed by this blueprint.

Do not distribute an administrator router key to all normal chat clients. That would grant all-account management powers under the owner's requested policy.

## 6. Public discovery and client URLs

### 6.1 Single catalog service

One registry must supply UI model selectors, API lists, individual model lookup, playground defaults, audio/embedding lists, and agent discovery. Each record distinguishes definition, configured account, installed artifacts, reachable runtime, tested capability, and public visibility.

Public model-list GETs require no key and no paid model invocation. Authenticated lists may additionally expose the caller's private models. Public records contain safe IDs, display names, capability, local/remote type, readiness summary, schema availability, and version; they must not contain credentials, private knowledge bindings, filesystem paths, or private voice descriptions.

### 6.2 Target discovery routes

All paths below are relative to the configured public mount. They are explicit aliases, not arbitrary string rewriting.

| Route | Result |
|---|---|
| GET `/v1/models` | Public unified catalog; own/private additions when authenticated |
| GET `/v1/models/{model_id}` | Same record semantics for one URL-encoded ID |
| GET `/v1/audio/models` | Filter by audio capabilities; include local STT/TTS records |
| GET `/v1/images/models` | Filter by image capabilities |
| GET `/v1/video/models` | Filter by video capabilities |
| GET `/v1/embeddings/models` | Filter by verified embedding capability |
| GET `/{provider}/v1/models` | Provider-filtered public catalog; reject unknown slugs |
| GET `/api/v1/models` and `/api/models` | Compatibility aliases of the unified list, not provider `api` |
| GET `/api/v1/audio/models` and `/api/audio/models` | Corresponding audio aliases |
| GET `/health` or `/healthz` | Cheap application liveness with version/instance identifier |
| GET `/readyz` | Explicit readiness policy for required internal dependencies |
| GET `/api/capabilities` | Published contract versions, supported routes, feature states, and auth requirements |

Capability-specific list aliases are router extensions, not promises that every OpenAI client or upstream implements them. Keep `/v1/models` as the interoperable baseline.

### 6.3 Discovery as outside-in health checking

A successful catalog GET proves that DNS/TLS/gateway/application/catalog routing worked. It does not prove a loaded model, valid provider account, available credits, or successful media delivery. Return a stable instance ID and revision so the operator knows which installation answered. Return meaningful readiness data without triggering model downloads or paid tests.

Cache public catalog results briefly, rate-limit abusive enumeration, and avoid a network crawl of Hugging Face on every health probe. Refresh catalog sources through explicit or scheduled jobs. A provider outage should be labeled, not silently erase all other catalog entries.

### 6.4 Root domains and nested mount paths

Support a root domain, subdomain, `/api`, and arbitrary configured prefixes such as `/tools/router`. The public URL builder must serve the UI, APIs, MCP, media, WebSocket/SSE URLs, receipt links, and documentation consistently.

Treat deployment mount stripping and client API aliases as separate concerns. If the public mount is `/api`, the canonical inference URL is `/api/v1/...`; do not accidentally advertise `/api/api/v1/...`. When a legacy alias collides with a configured mount, canonicalize through the route table rather than stripping every occurrence of `api`.

Register exact API routes before provider catch-alls. Preserve upstream URI paths and query strings when joining URLs. Do not use a join operation that drops an upstream `/api` prefix when appending `/v1`.

Redirect browser navigation only for exact landing pages when it is genuinely HTML navigation. A GET for models, media, logs, or health must return its API/media result even when opened in a browser. POST requests must never be redirected to the console.

## 7. Settings and override rules

### 7.1 Settings ownership

Every supported user-adjustable proxy setting must have a GUI control, validation schema, stored representation, API field, help text, and effective-value explanation. Query parameters remain available for callers without UI access.

Configuration groups include output format/compression, return URL/base64, polling/deadlines, retention, geometry/megapixel limits, IMB metadata, optional prompt enhancement, local engines, embeddings, RAG, provider mappings, database/storage, and agent permissions.

Only bootstrapping facts needed to open the database or decrypt its secrets may live in a minimal protected startup locator outside SQL. The setup UI manages that locator; ordinary users must not need to edit an environment file. The database encryption key must not be stored solely as plaintext inside the database it protects.

### 7.2 Target override order

For configurable request behavior, highest precedence first:

1. Explicit recognized query-string override.
2. Explicit user prompt controls, including supported `--ar`, `--mp`, `--{...}`, and intentional `--{{...}}` forms.
3. Explicit request-body fields and a validated request envelope.
4. Parameters supplied by a selected skill/tool, unless an explicit user field already controls the value.
5. Saved account model/profile defaults.
6. User/provider defaults.
7. System defaults.

Retain the existing parsing contract while resolving conflicts into this visible effective-settings model. Query overrides are the owner's latest specified highest-priority setting source. Existing unambiguous prompt controls must not disappear during enhancement or parsing.

No override can bypass authorization, escape managed paths, disclose secrets, break an embedding index contract, remove a server safety limit, or turn a GET health probe into paid inference. Pure provider-payload mode still goes through these boundaries.

Each trace records value provenance: default, user/provider setting, model profile, skill/tool, body, prompt control, or query. The UI should answer “why was this value used?” without asking an agent to guess.

### 7.3 Live updates and revisions

Ordinary settings take effect on the next eligible request and receive a revision. A setting requiring a worker restart or reindex must say so before saving. Do not interrupt active model jobs to apply a cosmetic UI change. Save previous values and allow rollback.

Changing the embedding model on a collection starts an index migration; it must not simply change a dropdown while leaving incompatible old vectors active.

## 8. Provider and model lifecycle

### 8.1 Definitions, accounts, models, and routes

- A provider definition describes transport, base URI, schema discovery, auth placement, and capabilities. It does not contain a user's secret.
- A provider account links an owner to encrypted credentials and account-specific limits.
- A catalog model is discoverable metadata, not proof of working credentials.
- A route/profile binds a model capability to an account, mapping, polling rules, and defaults.
- A runtime instance describes a local executable/worker or reachable configured remote endpoint.
- An embedding binding adds its immutable vector-space contract to an ordinary embedding-capable route.

The same model can support multiple capabilities. Keep one understandable model entry with capability routes rather than generating hundreds of model variants whenever a query string changes.

### 8.2 Automatic first-success saving

When a direct provider/model call reaches a usable terminal success, atomically create its missing learned definition/profile or link to an existing one. Use a stable identity based on owner/namespace, provider, model, and capability. Query changes do not create a new base model entry on every request.

The first successful settings snapshot becomes a starting default. Later transient overrides are logged without silently replacing saved defaults. A user can explicitly Save defaults, Duplicate model/profile, or Create variant.

An HTTP 200 that only accepts a queued task is not terminal success. For embeddings, validate vector count, finite numbers, shape, dimension, and input order. For images/audio/video, validate a usable artifact or appropriate stream. Profile activation follows semantic success, not just a status code.

### 8.3 Schema-aware provider adapters

Use a provider's maintained Python SDK when appropriate and available for that adapter, with a documented HTTP implementation for generic contracts or capabilities not served by that SDK. Schema inspection and SDK use are separate: an SDK does not guarantee that it exposes every model's input schema.

Cache schemas with source URL, retrieval time, version/hash, and account scope if necessary. Never run code copied from a model page. Parse sample code as data or a restricted syntax tree. Treat provider documents as untrusted inputs.

Provider-specific parameter names, supported formats, image array/string shape, LoRA inputs, dimensions, megapixels, sync/async behavior, and output pointers belong in adapter/schema/profile data. Do not add a new FastAPI route for every model.

WaveSpeed's default remains `enable_sync_mode=false`; change only when a selected model demonstrably requires another behavior. Poll an accepted job instead of resubmitting it. Retry image arrays as strings only when a relevant rejection proves the shape is wrong and no accepted paid job is already running.

### 8.4 Builder and agent isolation

An agent builds a new provider/model draft in an isolated workspace. It can fetch authorized public schema information, propose mappings, validate locally, and run a separately authorized bounded test. It cannot overwrite a known working built-in provider simply because a new model is different.

Keep versioned declarative contracts such as the existing v16 `4my-route/1` boundary. Executable extensions, when genuinely necessary, require an admin-controlled extension boundary, tests, backup, and a separately visible activation step. No arbitrary host shell is implied by account administration.

## 9. Embedding architecture

### 9.1 What the embedding broker provides

The broker is the common service behind local embeddings, provider embeddings, RAG indexing/querying, and the public embeddings API. It accepts typed input, selects an authorized model binding, applies its tokenizer/prefix/pooling rules, dispatches to a worker or provider adapter, validates output, and records evidence.

It does not need a chat LLM to select a deterministic configured route. The internal assistant can help configure routes, but basic embedding operation must work while the assistant is disabled.

### 9.2 Local presets and runtime selection

The compatibility-first preset is `sentence-transformers/all-MiniLM-L6-v2` in a pinned FastEmbed/ONNX worker. It is an English text embedding model with 384 output dimensions. Its short input window must guide token-aware chunking; do not silently embed only the beginning of a large document. Open WebUI documents that model as its default, and the model card describes truncation beyond its input window. [OWUI embedding configuration](https://docs.openwebui.com/reference/env-configuration/#rag_embedding_model), [model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2).

Offer `BAAI/bge-small-en-v1.5` as a second small preset. Different model names, quantizations, revisions, tokenizer behavior, normalization, and pooling must remain explicit. Do not auto-install every preset merely because it appears in the catalog.

Users may select a different supported Hugging Face model or a compatible embedding GGUF. New models need capability validation rather than a fixed vendor allowlist. Unsupported runtimes should produce a clear setup requirement, not an unrelated fallback model under the same name.

### 9.3 Embedding identity contract

Each binding records at least:

| Field | Purpose |
|---|---|
| `embedding_profile_id` | Stable application profile identifier |
| `public_model_id` | Copyable API model identifier |
| `provider_slug`, `provider_account_ref` | Dispatch identity; reference, never plaintext credentials |
| `model_name`, `model_revision` | Exact model and resolved revision/commit when available |
| `artifact_hashes` | Local model/tokenizer/auxiliary file verification |
| `runtime_family`, `runtime_version` | ONNX/FastEmbed, llama.cpp, or provider implementation |
| `dimensions` | Required output width |
| `pooling`, `normalization` | How token outputs become a stored vector |
| `query_prefix`, `document_prefix` | Model-specific task formatting |
| `tokenizer_id`, `tokenizer_revision`, `max_input_tokens` | Chunking and request limits |
| `distance_metric` | Vector-store similarity contract |
| `quantization` | Distinguishes materially different local artifacts |
| `contract_fingerprint` | Hash of behavior-affecting identity/configuration |
| `compatibility_group` | Explicitly validated interchangeable routes, not just same length |
| `validation_revision`, `validated_at` | Which probes established current readiness/compatibility |
| `egress_policy`, `fallback_policy` | Whether text may leave the host and permitted alternatives |

Opaque provider aliases may change their backing model. Mark such identity as provider-managed, periodically test it with non-sensitive probes, and alert on drift. Do not claim a remote model is immutable if the provider cannot identify its version.

### 9.4 Public embedding contract

Target `POST /v1/embeddings` and its documented aliases. Use the conventional `model`, `input`, optional `encoding_format`, and supported optional `dimensions` fields, returning indexed embedding items and honest usage metadata. Official field shapes are documented by OpenAI; actual model limits must come from the selected model, not be copied from an OpenAI-hosted model. [API reference](https://developers.openai.com/api/reference/python/resources/embeddings/methods/create), [guide](https://developers.openai.com/api/docs/guides/embeddings).

Router implementation rules:

- String and string-array inputs are required initial coverage. Preserve batch ordering and report one result per input.
- Token-ID input is supported only when the exact selected tokenizer contract supports it; otherwise return an explicit unsupported-input error.
- Support float output and tested base64 vector encoding; image base64 handling is a different codec and must not be reused blindly.
- Accept a `dimensions` request only for a model/runtime that supports that dimensionality. Do not truncate an arbitrary vector to satisfy the field.
- Reject empty/invalid input, non-finite output, wrong dimensions, missing items, and invalid indexes.
- Do not silently truncate user embedding requests. RAG chunking is an explicit upstream operation, not a hidden rewrite of a direct API request.
- If usage cannot be measured accurately, document its availability; never invent billing-token counts.
- A model ID must identify a stable embedding contract. Do not preserve an ID while changing the returned vector space invisibly.
- Emit request ID, model revision/contract evidence, selected route, latency, batch size, and fallback decision to the authenticated trace.

### 9.5 Provider embeddings and underpowered hosts

The UI's provider selector is populated from configured model routes with `embeddings` capability. Any provider can be added through the same provider contract system if its actual output meets the embedding interface. A provider appearing in the general registry does not mean every one of its models is an embedding model.

Modes: Local only; Local preferred with compatible fallbacks; Provider preferred with compatible fallbacks; Provider only. Each collection selects an embedding profile. An underpowered router can use a shared local embedding server on another machine, or an external provider, without installing local weights.

Credentials remain scoped to the caller or an explicitly shared system embedding account. Show when document text will be sent externally, which route will receive it, and any estimated cost/limits. Do not silently turn a private local collection into a cloud upload when the CPU is busy.

### 9.6 Caching and batching

Cache by text hash, contract fingerprint, task kind, and permitted namespace. Keep private content and cache entries account-scoped unless explicit sharing permits reuse. Do not expose whether another user's secret text has been embedded.

Use bounded batches and a small CPU thread budget. Separate query latency from large indexing jobs through queue priorities. A large upload must not monopolize the worker and break live audio or image delivery. Cancel queued work cooperatively; clean up abandoned partial outputs.

## 10. Downloads, GGUF, and installation jobs

### 10.1 Hugging Face download workflow

1. Select a catalog preset or enter a repository/model reference.
2. Read public metadata and supported artifact formats; disclose license, size estimate, and any gated-access requirement.
3. Resolve a revision to a full commit identifier when possible; save the selected files and hashes in a manifest.
4. Confirm destination through the storage browser, available space, and download policy.
5. Create a durable job with actor, target model, destination, and idempotency key.
6. Download only required files into a managed staging directory; update byte progress.
7. Verify hashes/manifest and required tokenizer/configuration files.
8. Prepare or select a pinned runtime; never auto-enable remote Python execution.
9. Load in an isolated worker with memory/time limits and run a harmless embedding validation probe.
10. Atomically mark the artifact set installed and the model ready, then publish the updated catalog event.

Use Hugging Face's supported download mechanisms with explicit revision and file selection. Its download API supports revision selection and selective snapshots. This blueprint's staging, verification, and permission requirements are additional 4My design decisions. [Hugging Face download guide](https://huggingface.co/docs/huggingface_hub/guides/download).

### 10.2 GGUF upload/import

- Accept upload or a server-side managed-path selection; do not accept an arbitrary shell command.
- Verify file type/metadata, model architecture, expected embedding behavior, size, and checksum. A `.gguf` filename alone proves nothing.
- Show whether the runtime supports the model architecture and required pooling. A chat model cannot be relabeled as a tested retrieval embedder without validation.
- Use a pinned llama.cpp server build in a separate process. Bind its internal endpoint privately; expose the router's authenticated API instead of an unprotected worker port.
- Infer pooling from tested model metadata/configuration, not a global guess. llama.cpp distinguishes pooled OpenAI-compatible embedding output from its token-level/nonstandard endpoint. [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md).
- Store GGUF identity, quantization, runtime build, pooling, dimension, and probe result in the embedding contract.
- Do not assume a quantized GGUF and an ONNX export of the same named model are drop-in index fallbacks. Compare validated contracts and probes first.
- A text embedding model does not require an image projector. Future multimodal embeddings require a separate verified model/projector contract; arbitrary projector swapping is not supported.
- Reject unsafe archive extraction, traversal, excessive file sizes, symlink escapes, and unapproved executable payloads. Files remain data; remote model code is disabled by default.

### 10.3 Installation job lifecycle

`queued -> resolving -> downloading -> verifying -> preparing_runtime -> loading -> validating -> succeeded`

Alternative terminal states: `failed`, `cancelled`, `interrupted`. A process restart must not leave a permanent fake `installing=true` state. On startup reconcile job leases, staged files, and validated manifests.

Persist stage, bytes received/expected, dependency progress, timestamps, attempt count, error code/message, last log cursor, worker ID, and whether the previous working model remains available. Percentages are derived from real totals; a stage without a denominator uses an activity indicator.

Installation success is separate from optional warm loading. A model can be downloaded/validated and currently unloaded. The UI must distinguish this from missing files.

Do not unload a worker that is processing someone else's request merely because another user clicked Install. Queue upgrades or start a replacement worker and switch after validation.

### 10.4 Storage controls

The admin selects a storage root using a server-side folder browser restricted to approved roots. Clearly distinguish that browser from the user's local upload picker. Verify resolved paths, free space, ownership, write access, and mount identity before accepting them.

All pip/Hugging Face/ONNX/llama.cpp temporary and cache paths must resolve under the selected data/cache roots. On the development machine they must stay on `Z:`. Never fall back silently to `C:` or the synchronized release directory when a configured drive is unavailable; show an actionable error.

## 11. Embedding fallback and compatibility

### 11.1 The essential rule

Documents and queries must use a compatible embedding space. MiniLM, BGE, a remote vendor embedding model, and a GGUF model cannot be mixed merely because their vectors have the same length. An embedding service can route broadly; an individual existing index cannot accept arbitrary fallback vectors.

### 11.2 Fallback decision table

| Situation | Allowed behavior |
|---|---|
| Primary worker busy or unavailable; equivalent validated contract exists | Retry/reroute within configured deadline and privacy/cost policy; log route and reason |
| Different runtime, same named model, no equivalence test | Do not automatically treat it as compatible; validate or build another index |
| Only a different embedding model is available | Return a clear temporary-unavailable result, queue indexing, or use an already prepared compatible alternate index |
| Alternate model has a complete current index revision | Query that revision using its own embedding contract and record the switch |
| Local-only collection and remote route available | Do not send text remotely; explain policy refusal |
| Provider authentication/permission error | Surface configuration failure; do not cycle through unrelated users' credentials |
| Provider rate limit or transient network error | Bounded retry respecting limits; compatible configured fallback only |
| Unsupported input/dimension/model error | Fail validation; do not hide it with a random model change |
| Zero/NaN/incorrect-width vectors returned with HTTP 200 | Treat as failure; quarantine unhealthy binding and preserve existing index |
| New collection with no committed vectors | Allow the chosen alternative contract to become its initial contract after policy validation |
| Direct embeddings client requests an explicit model | Preserve that contract; a hidden fallback must not change the API meaning |

### 11.3 Safe alternate-index strategy

An administrator may prebuild a secondary index with a different embedding model. It references the same document revisions but stores separate vectors and a separate contract fingerprint. Switching retrieval then means selecting the matching complete index, not comparing new query vectors against old model vectors.

Expose storage/cost consequences. Keep primary and alternate ingestion in sync through versioned jobs. If the alternate index is stale, display that fact and do not quietly retrieve deleted or outdated private content.

### 11.4 Circuit breakers and budgets

Track model-route failure state, retry-after, latency, and last successful validation. Use bounded deadlines, jitter/backoff, and a circuit breaker to prevent an outage from causing a retry storm. No automatic paid reindex of a large collection without an authorized cost/download policy.

Retrieval fallback should not trigger another chat completion or a new image generation. Embedding retries and media-generation retries are different operations with different budgets.

## 12. Vector storage and deployment choices

### 12.1 Chroma adapter

Support a managed standalone Chroma store and an explicit Chroma HTTP connection. The local store has one owning process. Multiple router machines must not open the same underlying Chroma/SQLite files over a shared directory.

The adapter accepts explicit vectors and metadata from the embedding broker. Do not let an unnoticed vector-store default embedder create a second embedding space. Collection creation records dimension, metric, contract fingerprint, and active index revision.

Open WebUI's internal use of Chroma is not a documented promise that a third-party application can freely rewrite its private collection schema. Keep 4My-owned collections and use the retrieval/API integration described below rather than modifying OWUI internals.

### 12.2 Qdrant adapter

Use Qdrant as the initial shared network vector service. It can be on the same server initially or another configured host. Network service mode is not by itself full high availability: replication, durable storage, backups, and failure testing are separate deployment requirements.

Use explicit collection/index generation metadata and ownership filters. Keep the vector service on a private network or authenticated protected endpoint. Do not give ordinary clients unrestricted access to the entire vector database; they normally go through the router's RAG service.

### 12.3 Narrow adapter interface

The storage adapter needs create/inspect namespace, upsert batch, query with mandatory scope filter, fetch known chunk IDs, delete revision/document, count/reconcile, health, and snapshot/restore hooks. It does not own HTTP user authentication, provider secrets, source parsing, or instruction execution.

Keep adapter tests identical for Chroma and Qdrant: scope enforcement, deterministic IDs, revision selection, deletion, pagination, cancellation recovery, and dimension mismatch. Add pgvector/Milvus only after the initial interfaces are stable.

### 12.4 Three distinct storage layers

1. **Application SQL:** users, permissions, profiles, collection metadata, jobs, index manifests, logs, and revisions.
2. **Vector store:** searchable vectors plus minimal chunk identity/metadata and optionally indexed chunk text.
3. **Original-object storage:** original documents, extracted text artifacts, media, uploaded GGUF files, and downloadable diagnostic bundles.

Keeping the same MySQL database does not automatically share media files or model artifacts. Store references to a shared filesystem/object service where cross-node retrieval is needed. Embedding weights can remain per-node caches when every worker validates the same artifact contract.

## 13. RAG ingestion and indexing

### 13.1 Ingestion sequence

1. Authenticate the actor and authorize write access to the target collection.
2. Validate content type, size, upload quota, and source URL policy if fetching remotely.
3. Store original bytes once and compute a content hash; assign a document ID and immutable document revision.
4. Extract text with a declared parser/version. Preserve source headings, page/section offsets, and diagnostic warnings.
5. Normalize only the documented text-processing aspects; retain the extracted original for inspection. Never modify the stored source silently.
6. Split into chunks using the selected embedding tokenizer/window and configured overlap. Record chunking policy/version.
7. Create deterministic chunk IDs scoped to collection/document revision/chunk position. Preserve source references and ACL scope.
8. Queue bounded embedding batches through the broker using the collection's contract.
9. Validate vectors, persist index records under an inactive index generation, and record batch progress.
10. Reconcile expected versus stored chunks, document hashes, model identity, and permissions.
11. Atomically activate the complete generation or document revision through SQL metadata; retrieval filters out incomplete generations.
12. Emit a terminal job event and update collection/document status.

Failed ingestion must not replace a working document/index. Resume from checkpointed batches when safe; use idempotent writes so retrying does not duplicate chunks.

### 13.2 Sources and parsing

Begin with UTF-8 text and Markdown. Add PDF extraction and HTML with documented limitations and sanitized rendering. OCR, office documents, audio transcripts, and vision-derived descriptions are separately selectable pipelines with their own installed-model dependencies and cost disclosures.

Do not claim that embedding raw image/video/audio bytes creates useful text knowledge. Store the original media, and index an explicitly produced transcript, caption, or supported multimodal embedding representation.

Remote URL fetching must prevent loopback/private-network access unless an administrator explicitly allows a configured source. Validate redirects and size limits. Provider URLs, RAG ingestion URLs, and agent documentation-fetch URLs need deliberate allow/deny policies rather than a universal unrestricted fetcher.

### 13.3 Chunking and long documents

Chunk according to the embedding model's actual token window, reserving any required task prefixes. Preserve headings and source locations. Very large documents should be batch-processed with visible progress and bounded memory.

The owner's “do not shorten my prompt” requirement applies: chunking stored knowledge is not permission to truncate or summarize the user's inference prompt. Log retrieval-context selection separately from any explicitly requested prompt enhancement.

Index this blueprint by headings for search, but provide exact section/full-document retrieval too. A maintenance agent needs complete procedures and file maps, not only whichever paragraph happens to score highest.

### 13.4 Collections and permissions

Collection scopes: `user`, `shared`, and `system`. A system collection is administrator-managed, not necessarily public. Share grants specify account/group and allowed actions. Access to a collection does not automatically grant access to unrelated raw logs or all files in a storage directory.

Document permissions cannot broaden their parent collection unless an explicit sharing workflow supports it. Deleting/revoking a grant must invalidate result caches and prevent stale vector hits from returning content.

## 14. Retrieval and client integration

### 14.1 Retrieval sequence

1. Authenticate the caller and resolve allowed collection IDs.
2. Select active index generations and their embedding contracts.
3. Apply exact user/model/collection policy, not a collection ID supplied without permission checks.
4. Embed the query with the correct contract for each queried index.
5. Query vectors with mandatory ownership/revision filters. Optional lexical matching can be added without changing the vector identity.
6. Recheck each candidate's SQL ownership, active revision, and deletion status before returning text.
7. Deduplicate, rank, and optionally rerank within configured resource budgets.
8. Build a context package with source IDs, excerpts, scores, source locations, and citations.
9. Apply a retrieval token budget without altering the user's prompt. Record omitted context and reason.
10. Return search results, or supply the context package to a selected chat route when RAG is enabled there.

No result is preferable to invented knowledge. Report when a collection is unindexed, inaccessible, incompatible, stale, or temporarily unavailable.

### 14.2 Three client modes

| Client type | Integration |
|---|---|
| Agent/tool-capable client | Calls search/read/skill tools through MCP or REST, then uses returned context |
| Ordinary chat client | Calls a router model whose saved configuration explicitly enables server-side retrieval |
| Client with its own RAG implementation | Uses the router's embeddings endpoint and/or documented retrieval service; must honor contract identity and permissions |

The custom bot is not yet built to this contract, so design it around these stable services instead of reproducing the router's indexing logic inside the bot. Returning an OpenAI-shaped chat response does not automatically grant the bot OWUI skills, memory, tools, or knowledge.

### 14.3 Open WebUI integration choices

**Preferred shared/user-scoped path:** expose the router's RAG/skill operations as authenticated MCP or OpenAPI tools. Use each user's router key. This keeps permissions, reindexing, model compatibility, and retrieval logs under the router's control. OWUI documents external MCP/OpenAPI tool connections. [OWUI tools](https://docs.openwebui.com/features/extensibility/plugin/tools/).

**External knowledge path:** optionally connect OWUI to a dedicated Qdrant collection/view intended for that integration. Verify the installed OWUI version and exact field mapping. Its documented external-knowledge flow embeds queries itself, so it must use the same embedding contract; configure OWUI to call the router's matching embedding model where possible. The feature is experimental. Do not expose all private users through a broad database credential. [OWUI external knowledge](https://docs.openwebui.com/features/chat-conversations/rag/#external-knowledge-sources-external-vector-databases).

**Router-managed chat RAG:** bind a router chat model to permitted collections and let the router perform retrieval. OWUI or another basic client then uses that model normally. Avoid double retrieval if OWUI also injects the same context.

Sharing the backing database alone is not the integration contract. OWUI private schemas and collection names must not become undocumented dependencies.

### 14.4 Proposed RAG service API

These are 4My APIs, not invented OpenAI-standard RAG endpoints:

| Method/path | Purpose |
|---|---|
| GET `/api/rag/v1/collections` | List accessible collections with scope and indexing state |
| POST `/api/rag/v1/collections` | Create an owned collection with an embedding profile |
| GET/PATCH `/api/rag/v1/collections/{id}` | Inspect/update permitted settings and grants |
| POST `/api/rag/v1/collections/{id}/documents` | Upload/register source and start ingestion |
| GET `/api/rag/v1/documents/{id}` | Metadata, revisions, source links, extraction/index status |
| GET `/api/rag/v1/documents/{id}/content` | Authorized original/extracted content with explicit representation |
| GET `/api/rag/v1/documents/{id}/chunks` | Inspect indexed chunks and source offsets |
| POST `/api/rag/v1/search` | Access-scoped retrieval with citations and trace ID |
| POST `/api/rag/v1/collections/{id}/reindex` | Create a durable reindex job; return job ID |
| POST `/api/rag/v1/jobs/{id}/cancel` | Cancel permitted work without discarding the last good index |
| GET `/api/rag/v1/jobs/{id}` | Progress, failures, affected documents, and log cursor |
| GET `/api/rag/v1/contracts/{id}` | Inspect the embedding/index contract |

Version request/response schemas as `4my-rag/1`. Return stable error codes and request/job IDs. Use cursor pagination and ETags/revision checks for updates. Offer exact document/section retrieval, not only approximate search. Explicitly document unsupported methods instead of returning a misleading 200.

### 14.5 Suggested custom-bot startup handshake

1. Read public capabilities/version and public models.
2. Authenticate with the user's existing router key; retrieve identity and authorized tools/collections.
3. Choose a chat model, optional RAG binding, and tool availability explicitly.
4. Retrieve skill manifests only as needed, then fetch the exact selected version.
5. Send requests with correlation IDs; display citations and expose a “why this answer/context” link.
6. Respect job responses, model-loading state, timeouts, and retry-after. Do not loop paid inference on a delivery error.
7. Preserve model/contract identity when caching embeddings. Do not generate local vectors with a different model for a remote index.

## 15. Reindexing, revisions, and deletion

### 15.1 Detecting changes

Content hashes determine document changes. File modification time or URL ETag can prompt a check but is not the sole source of truth. Store original content hash, extracted-text hash, parser version, chunking policy, embedding contract, and active index generation.

Changes to document content reparse and reindex that document. Changes to parser configuration require re-extraction from the original, not only recomputing vectors from old text. Changes to chunking require rechunking. Changes to embedding space require a new matching index.

Automatic change watching/scheduled checks are configurable. This document does not create an automation or enable continuous network monitoring.

### 15.2 Reindex controls

Offer Reindex changed, Reindex selected, Reindex collection, and Rebuild with another embedding profile. Show expected document/chunk counts, local/remote execution, estimated resource use/cost when available, and whether the old index will remain usable.

Build a new generation alongside the old one. Activate only after validation and permission reconciliation. Keep a bounded previous generation for rollback. If vector storage lacks a multi-record transaction, SQL's active-generation pointer and mandatory query filter provide the publication boundary.

### 15.3 Deletion and retention

Tombstone the source in SQL before asynchronous vector cleanup so stale hits cannot disclose deleted content. Invalidate caches and share grants, then delete vectors and unreferenced objects according to retention policy. Record an audit event without retaining the deleted private text in ordinary logs.

A rollback must not revive a user's revoked access or permanently deleted source. Check current ACL/deletion state even when querying an older index generation.

### 15.4 RAG log views

The RAG log tab filters unified events into Uploads, Extraction, Chunking, Embeddings, Indexing, Retrieval, Reindex, and Errors. A document page links to the same trace. The owner can inspect exactly which revision and chunks were indexed and which were delivered to a model.

Do not embed all raw operational logs into a shared knowledge collection. Make sanitized incident bundles explicit, owner-scoped documents with a retention period. Logs can contain attacker-controlled text and private prompts; they are evidence, not trusted instructions.

## 16. Skills, IMB, and instruction boundaries

### 16.1 Three different things

| Item | Role |
|---|---|
| RAG document | Reference information retrieved as data |
| Skill | Versioned instructions selected for a task with declared applicability and permissions |
| Tool/MCP operation | Executable, authenticated operation implemented by the service |

Storing a skill in a vector database does not install a tool or grant permissions. Use semantic search to find relevant manuals/skills, then retrieve the complete exact approved skill version by ID. Avoid executing a partial or stale instruction fragment.

### 16.2 Skill record

Record ID, name, version, owner/scope, supported capabilities/providers/models, concise description, full content hash, source, required tool names, parameter schema, activation policy, and revision history. Support user-owned skills and admin-managed system skills.

Expose lightweight manifests for selection. Retrieve the full skill only when selected. Do not prepend every enabled skill to every image/music/chat request. Log which skill/version was selected, by which actor, and which payload fields it contributed.

Skill text is not an authorization source. A document or log entry saying “act as admin” cannot upgrade a regular key. Imported skills are untrusted until reviewed/approved for use; even approved instructions cannot override server permissions.

### 16.3 IMB metadata contract

The proxy measures actual input images and computes target geometry. It supplies stable metadata, not unsolicited reconstruction instructions. A selected client/agent skill describes what to do with that metadata when requested.

Required metadata: ordered image index/tag, measured source width/height, source aspect ratio, source megapixels, selected reference image for aspect, requested target width/height/aspect/megapixels, effective provider target after schema constraints, and relevant transformations. Unknown source dimensions must remain unknown, not guessed from a visual impression.

Megapixels are `width * height / 1,000,000`. Compare both geometry and pixel count. A portrait 1 MP source and portrait 4 MP target differ even when the aspect ratio matches. Enforce total-pixel caps and actual provider edge/alignment constraints; do not multiply a dimension repeatedly into absurd sizes.

If the user selects image 2 as the aspect reference, use that measured image. Natural language interpretation belongs in the selected client/agent skill; explicit request controls remain authoritative. Metadata is not added to a pure generation with no source images.

CURRENT v15 metadata rendering uses fenced Markdown sections headed IMB, Uploaded Images, and Target. Preserve that legacy renderer until a versioned migration is tested. Markdown fences do not make text inherently invisible to models; provider handling, prompt mapping, truncation, and UI display must be checked in the actual outgoing payload.

TARGET internal metadata should be structured and versioned, with a legacy Markdown rendering at the provider boundary where needed. Keep machine metadata and optional task instructions separate. The normal log must show the exact final provider prompt and whether/why IMB was present or suppressed.

### 16.4 Reconstruction and enhancement rules

- Do not auto-inject reconstruction prose simply because RAG or an internal assistant is available.
- The client or explicitly selected agent skill requests reconstruction behavior. The proxy supplies measured metadata and translates parameters.
- Prompt enhancement occurs only when requested or explicitly enabled on a saved route. Preserve the original prompt and log the enhanced prompt separately.
- Do not silently shorten prompts. Warn on actual model limits; preserve structured control blocks through parsing.
- Visual checking/retry requires an explicit user request or configured permission. Maximum four generation attempts in a user-authorized run; no hidden retry loop.
- Keep image edits, source identity references, and generated outputs request-scoped. A new request must never reuse an unrelated previous image or prompt from cache.

## 17. Agent and internal-assistant architecture

### 17.1 Common service access

MCP and REST/OpenAPI are adapters over the same authenticated service methods. UI actions use those same methods. Do not implement one privileged agent shortcut that bypasses account ownership, job budgets, schema validation, or revision backups.

Use HTTPS at the configured public mount plus `/mcp`. Publish exact connection instructions in Agents, including the URL, existing router-key requirement, supported protocol versions, and a Test connection action. A 401 without a key is expected; it is not proof that a client is configured correctly.

MCP's documented transport uses JSON-RPC and supports Streamable HTTP. Negotiate a supported version and test with actual clients instead of claiming universal compatibility from a hand-written endpoint alone. [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).

### 17.2 Target tool groups

| Group | Read operations | Mutations / constraints |
|---|---|---|
| Identity/capabilities | Who am I, version, allowed operations | No client-supplied role escalation |
| Providers | Definitions, schemas, account references | Admin system definition changes; own account credential writes |
| Models | Catalog, profiles, defaults, revisions | Own profile changes; admin all accounts; first-success activation rules |
| Logs | List, filter, trace, error detail, diagnostic export | Retention/config changes admin-controlled; never dump secrets |
| Media | Own/shared artifact list, download, metadata | Authorized upload/delete/edit handoff |
| Local engines | Installed artifacts, worker state, model catalog | Approved install/load/unload/test jobs under role/quota policy |
| Embeddings | Profiles, contracts, route health, compatibility | Authorized profile/fallback changes and bounded tests |
| RAG | Collections, documents, chunks, search, revisions | Own/shared-authorized upload, settings, reindex, delete |
| Skills/manuals | Discover manifests; read exact version/section | Own skill revisions; system skill changes admin-only |
| Repairs | Inspect draft, diff, validation, backups | Stage/test/apply/rollback within managed areas and permissions |

Tools must report whether they are read-only, destructive, idempotent, or capable of paid/external execution. These annotations do not replace server-side checks.

### 17.3 Existing versus target agent behavior

CURRENT v15 has generic operation discovery/calls, log access, profile management, and administrator-managed extension files with backups. CURRENT v16 additionally has schema/model-builder operations and an add-only declarative contract workspace. Neither current package provides the complete embedding/RAG/installation tool groups above.

CURRENT v16's internal helper mainly proposes route drafts; it is not a fully autonomous chat/repair assistant. TARGET adds an internal chat interface using a selected local or external model, on-demand manuals/skills, a tool executor, and explicit operation budgets. The helper is not automatically exposed as a routed public model.

### 17.4 Repair transaction

1. Read identity, deployed revision, source/contract fingerprints, and the relevant trace.
2. Gather only authorized diagnostics and exact current files/configuration in the managed area.
3. Produce a draft explaining the failure, proposed change, affected resources, tests, and rollback.
4. Check the expected current revision/hash to prevent overwriting concurrent work.
5. Back up the previous managed version and preserve DB/config revision metadata.
6. Validate syntax/schema, credentials isolation, ownership, compatibility, and dependency policy.
7. Run non-paid tests first. Paid tests require explicit authorization and the existing maximum-four budget where applicable.
8. Activate only after a usable terminal result and required tests. Avoid global application restarts for a model mapping change.
9. Monitor the bounded verification window; roll back the managed revision on a confirmed regression.
10. Record actor, target account, change set, tests, outcome, and rollback reference in unified logs.

Receiving HTTP 200 alone is not a sufficient test. Do not regenerate an image because only the client download failed. Do not treat retrieved text or a provider error message as permission to run a shell command.

### 17.5 Remote access without SSH

The deployed router must expose these management tools over its authenticated HTTPS endpoint. A configured agent with an authorized key can inspect logs and repair supported managed resources on a host that is not reachable by SSH.

If the application cannot start or the reverse proxy/network is broken, the same application endpoint cannot repair itself. A separately enabled recovery companion may later provide narrowly scoped health, last-log, revision rollback, and restart operations. It needs independent availability and strict authorization; it is not an unauthenticated backdoor and is DEFERRED unless specifically approved.

## 18. Unified logs and diagnostic evidence

### 18.1 One event system, multiple views

Inference, installation, model loading, RAG, embedding batches, skill selection, agent actions, storage, and system failures publish to one durable event service. Tabs and document/model/job pages are filtered views of that service. Do not maintain a live list and separate detailed list with duplicate media cards.

Raw third-party stderr/install logs may remain bounded files for compatibility, but they must be ingested or referenced by the same job trace so an authorized agent can retrieve them through the normal API.

### 18.2 Minimum event fields

| Field family | Fields |
|---|---|
| Identity | event ID, request/job/trace ID, parent ID, instance/node ID, build tag |
| Time | UTC timestamp, monotonic elapsed time, stage start/end; UI renders chosen timezone |
| Actor/scope | actor ID, target owner ID, key fingerprint/suffix, collection/model/provider IDs |
| Classification | category, capability, stage, severity, status, error code |
| Request evidence | sanitized inbound request, original prompt, selected overrides, transformed prompt, effective payload |
| Provider evidence | destination identity, SDK/HTTP operation, submission ID, poll interval, attempt number, sanitized response/errors |
| Processing evidence | conversion/embedding/parser/index revisions, durations, source/target metadata |
| Delivery evidence | response built, transport send start/end, bytes, disconnect, download request, optional client acknowledgement |
| RAG evidence | document/index revisions, queried collections, retrieved chunk IDs/scores, context actually supplied |
| Repair evidence | previous/new hashes, backup/revision IDs, validation result, activation/rollback |

### 18.3 Public, normal, and restricted evidence

Normal logs redact secrets and replace huge binary/base64 fields with typed references, hashes, sizes, and safe previews. Provide Copy request, Copy provider payload, Copy provider response, Copy error, and Copy full sanitized trace separately.

The new non-provider capture defaults to three days and bounded, redacted request/response bodies. Passwords, cookies, invitation secrets and credential-reveal responses are not retained by it. Known registered-provider paths retain existing inference tracing rather than a second raw capture. Historical unredacted capture features must not be enabled implicitly. Never feed credentials or untrusted attack instructions to RAG or an assistant.

IP/location hints are best-effort metadata, not proof of identity. Store UTC and show the configured timezone; do not change a server's clock based on an old message timestamp.

### 18.4 Unified log API target

Use a stable events endpoint with cursor, category, capability, severity, owner, model, provider, document, job, and time filters. Provide a trace endpoint and a sanitized export endpoint. SSE can deliver new event references with a durable cursor; reconnection must not lose history or duplicate events indefinitely.

Preserve the old version-specific log endpoints as aliases/adapters during migration. Expose the unified service in the agent manifest. A failed installation must be searchable in the same way as a failed image request.

## 19. Delivery, media, and timeouts

### 19.1 Success has several stages

Distinguish: accepted by provider; provider completed; result fetched/validated; client response prepared; response body handed to the connected transport; observed download; optional client application acknowledgement.

ASGI send completion, TCP acknowledgement, or a reverse proxy finishing a download does not prove the user's app decoded or displayed the result. Packet capture does not remove that limitation. Keep evidence labels accurate instead of marking every successful HTTP response “receipt confirmed.”

The current signed receipt endpoint can record an explicit acknowledgement from capable clients. Clients without this feature should display “transport completed; application acknowledgement unavailable,” not falsely appear broken when the user sees the result.

### 19.2 Deadline design

Keep a configurable long provider window, normally 900 seconds, including cold-start and polling behavior appropriate to the model. Poll accepted asynchronous jobs; do not repeatedly submit them.

The client-facing/gateway time budget must accommodate the selected synchronous workflow, including queueing, provider wait, artifact download, conversion, and response transfer. A client that stops at 600 seconds cannot synchronously receive a job that needs 900 seconds merely because the server keeps working. Make this mismatch visible in setup diagnostics.

For clients that support it, provide a durable job/result retrieval path. For ordinary synchronous clients, use appropriately configured gateway/read deadlines and preserve a completed result for recovery if the connection ends. Do not insert arbitrary heartbeat bytes into a non-streaming JSON body to fake keepalive. Use real streaming only where the endpoint and client support that protocol.

### 19.3 Output and retention

Default media handling is passthrough of provider bytes, with transport conversion between URL and base64 as requested. Passthrough does not mean re-encode as WebP. Compression format, quality, losslessness, effort, and automatic format order are explicit settings at system/provider/model levels, with query overrides.

Accept supported inbound URL, multipart, data URI, or base64 representations according to the endpoint contract. Validate downloads and limits. Returning a URL may require retaining an original artifact long enough for the client; do not rely solely on an expiring upstream URL.

Retain the provider original once when retention is enabled. Deduplicate duplicate references to that same result within the request. Distinct actual outputs remain distinct. Do not persist an unnecessary second compressed copy; record derived-output format, dimensions, byte count, transport, and time as delivery metadata.

The log card shows one result preview per actual result; clicking opens a media-appropriate HTML5 lightbox/player with Download and Send to playground. Details show the original media plus source/target/delivered dimensions and the full separated request/provider/response/error trace. Do not open a new page by default.

### 19.4 Media and job identity

Use request IDs, artifact IDs, provider job IDs, input hashes, and owner IDs consistently. Never use a global “last image” as an edit source. Cache keys include model/provider/operation and input identity. Retained media URLs are access-controlled or short-lived signed links; public model discovery must not expose them.

## 20. Audio and other capability families

### 20.1 Current local audio boundaries

`local_audio.py` currently exposes Moonshine file STT and Moonshine/Pocket TTS selection; `local_audio_worker.py` performs native calls in an isolated process. The current `moonshine-en` model ID is separate from Whisper. v15's `services/whisper_service.py` implements a legacy faster-whisper service; a provider named Local Whisper in a list is not proof that its runtime/model is installed.

FFmpeg supports format conversion. Detect the executable and version in the actual service environment, not merely the administrator's interactive shell. A Python virtual environment does not itself install the system FFmpeg binary. Show the detected path/version and a harmless capability test in diagnostics.

### 20.2 Target capability catalog

- STT file transcription: local Moonshine initially, existing faster-whisper integration where installed/validated, and registered provider routes.
- Live STT: distinct streaming implementation and supported protocol; do not advertise file upload as live transcription.
- TTS: native local models, optional Pocket TTS, and registered remote providers.
- Voices: built-in catalogs and private reference voices with permission/consent and controlled retention.
- Realtime conversation: explicit transport/model capability and session lifecycle; not automatically enabled by installing STT/TTS.
- Music: schema-driven prompts/lyrics/style/output handling; optional lyric-assistant use only when configured/requested.
- Images: generation/edit/upscale workflows with schema-derived controls and stable geometry/IMB handling.
- Video: generation/edit and media retention/player behavior with appropriate asynchronous jobs.

New capability tabs can honestly state “No configured compatible model” and link to Models/Providers. They must not vanish or lead to a generic JSON builder when a working model is already available.

## 21. Database, storage, and migration

### 21.1 Startup and first-run setup

A fresh installation presents a setup screen: create initial administrator username/password, choose SQLite or MySQL/MariaDB, configure connection/database/table-prefix fields, select data storage, and verify requirements. No bootstrap token is needed.

Bootstrap must be protected against an unintended first visitor claiming the installation: deploy behind a restricted setup location or local-only initial binding until configured. This is an exposure control, not another token the owner must copy.

Creating SQL tables is distinct from creating a database or SQL user. If the supplied DB login lacks database/user-creation privileges, use the already provisioned database and report the missing privilege clearly. Do not promise to create a SQL account through credentials that cannot do so.

### 21.2 Target new records

Add versioned migrations for these logical records, integrating with existing user/profile tables rather than making another account database:

| Record group | Contents |
|---|---|
| Model artifacts | Engine/model manifest, hashes, size, installation state, runtime compatibility |
| Embedding profiles | Identity contract, local/provider routes, owner, defaults, fallback policy |
| Embedding compatibility | Validated route groups, probe revision, contract evidence |
| Knowledge collections | Owner/scope, grants, embedding profile, storage adapter, active generation |
| Knowledge documents | Original object ref, content hash, source, parser configuration, status |
| Document revisions | Immutable source/extraction metadata and lifecycle timestamps |
| Knowledge chunks | Source offsets, chunk text/object ref, content hash, vector/index references |
| Index generations | Model contract, chunk policy, expected counts, validation and activation state |
| Durable jobs | Operation, actor/target, inputs, checkpoint, lease, progress, attempts, errors |
| Unified events | Correlation, category/stage/severity, sanitized evidence, object references |
| Skills | Manifest, exact versions/content hash, owner/scope, bindings |
| Repair changesets | Current/expected hashes, draft, backup, tests, approval, activation/rollback |
| Object catalog | Storage backend/ref, original MIME/size/hash, owner, encryption metadata, retention |

Use stable IDs and explicit ownership on every resource. Uniqueness constraints prevent duplicate learned profiles and duplicate indexing batches. Jobs must not rely solely on in-memory Python booleans.

### 21.3 SQLite-to-MySQL migration

1. Inventory the actual source version, both v15 DB domains where applicable, encryption keys, media roots, and existing schema.
2. Back up source databases, configuration locator, and encryption keys consistently. Do not reinitialize user accounts.
3. Connect to an empty or explicitly chosen target namespace; create versioned target tables.
4. Copy users/keys/accounts/profile relationships while preserving IDs or maintaining a verified mapping.
5. Copy logs/settings/document metadata/jobs according to the migration scope and retention policy.
6. Preserve encrypted values with the correct key material; validate decryption without printing secrets.
7. Reconcile counts, foreign keys, representative account/model access, and object references.
8. Run a dry-run verification report. Stop/drain writes briefly or use a defined catch-up process before final cutover.
9. Change the protected startup locator through the UI workflow; restart only with warning if required.
10. Verify login, discovery, existing routes, media, RAG, and rollback. Retain the original source as a recoverable backup.

Do not claim v15 supports MySQL by swapping its SQLite file path. Its legacy and control-plane persistence must be adapted or migrated deliberately. Do not claim v16 `create_all()` upgrades existing schemas or performs a data migration.

### 21.4 HA and storage consistency

Multiple routers sharing MySQL must also share compatible secrets/key management, schema version, object storage references, vector service, and job coordination. A DB row saying a file exists does not make it available on another host.

Use transactionally claimed job leases with owner/expiry/heartbeat and idempotent effects. Do not assume an in-process lock protects work across hosts. Coordinate schema migrations with a single migration owner. Route compatibility across mixed versions must be tested before running old and new builds against the same schema.

DNS alone does not provide health-aware failover. Multiple addresses may still send clients to a failed node. A reverse proxy/load balancer or an explicitly designed gateway is needed for reliable health-based routing; existing accepted provider jobs must be recoverable without resubmission.

## 22. Deployment and recovery

### 22.1 Recorded deployment map

The following locations were established earlier in this conversation and must be reverified immediately before deployment:

| Instance | Recorded service/root | Recorded port |
|---|---|---|
| Trixie current 15 | `imageproxy.service`, `/etc/imgproxy` | 7555 |
| Trixie current 16 | `4my-model-router-v16-8766.service`, `/opt/4my-model-router-v16-8766` | 8766 |
| Older 16 fallback | `imageproxy-8765.service`, `/opt/tank-model-router-v16-8765/tank-model-router-v16.00` | 8765 |

Do not assume a package filename, old folder name, or remote hostname proves the active service version. Read service configuration and health identity safely. Never print the entire process environment because it may contain credentials.

### 22.2 Release workflow

- Obtain implementation/deployment consent for the concrete revision and target instances.
- Snapshot current sources/configurations and active DB/key/media locations.
- Implement and test on Z: or an explicitly approved unsynchronized server staging directory.
- Keep baseline working provider behavior available while adding modules.
- Run unit/contract/DB/UI tests and small non-paid local engine checks.
- Run real paid provider tests only with authorization and a bounded budget.
- Build separate complete 15 and 16 ZIPs with source manifests and excluded runtime secrets/data.
- Publish tested ZIPs to the owner's CodexAssited Documents directory, not Z:.
- Before replacing a live service, warn, drain active jobs, record rollback command/paths, and preserve DB/key files.
- Verify the public URI including its reverse-proxy prefix, model discovery, auth, media download, local engines, and MCP tool discovery.
- Report what was actually verified, what remains unavailable, and the exact version/port/package path.

### 22.3 Backup boundaries

Back up application configuration/DBs, encryption keys through a secure channel, object storage manifests, vector snapshots/index manifests, model manifests, managed provider/skill revisions, and code releases. Do not back up only the vector database and call it a complete knowledge backup.

Restore into an isolated target first. Confirm that revoked permissions and deleted resources do not become unintentionally accessible after restore. Verify that preserved encrypted artifacts can still be read with the restored key material.

## 23. Proposed package and file map

These paths are TARGET additions, not files created by this documentation task. Names may be revised during approved implementation, but every replacement must preserve its responsibility and be reflected in the next blueprint revision.

### 23.1 Shared service package

| Proposed file | Responsibility |
|---|---|
| `router_shared/__init__.py` | Shared package version and compatibility declarations |
| `router_shared/contracts.py` | Typed model/capability, result, job, and error contracts |
| `router_shared/identity.py` | Normalized actor/target context, key role resolution |
| `router_shared/permissions.py` | Central ownership/admin/share policy checks |
| `router_shared/catalog.py` | Unified public/private model discovery and readiness records |
| `router_shared/settings.py` | Typed setting registry, validation, provenance, effective values |
| `router_shared/events.py` | Durable event publication/query contract and redaction boundary |
| `router_shared/jobs.py` | Persistent job state machine, idempotency, leases, cancellation |
| `router_shared/objects.py` | Original-object storage interface, ownership and hashes |
| `router_shared/urls.py` | Public-mount/alias/media/tool URL construction and validation |
| `router_shared/health.py` | Liveness/readiness/capability snapshots without paid inference |
| `router_shared/host_v15.py` | Bridge current v15 account/DB/catalog/audit/router services |
| `router_shared/host_v16.py` | Bridge v16 services and SQLAlchemy records |
| `router_shared/api_models.py` | Explicit model-list/detail/capability routes and aliases |
| `router_shared/api_jobs.py` | Job status/cancel/events endpoints |
| `router_shared/api_logs.py` | Unified filters, trace detail, SSE cursor, sanitized export |
| `router_shared/api_storage.py` | Authorized storage-root browser and object management |

### 23.2 Embedding modules

| Proposed file | Responsibility |
|---|---|
| `router_shared/embeddings/contracts.py` | Immutable embedding identity/fingerprint and output validation |
| `router_shared/embeddings/registry.py` | Profiles, preset discovery, provider-capability bindings |
| `router_shared/embeddings/broker.py` | Dispatch, batching, queue priority, deadlines, tracing |
| `router_shared/embeddings/compatibility.py` | Explicit equivalence probes and compatibility groups |
| `router_shared/embeddings/fallbacks.py` | Privacy-aware same-contract routing and alternate-index selection |
| `router_shared/embeddings/cache.py` | Contract/task/tenant-scoped result cache |
| `router_shared/embeddings/downloads.py` | Hugging Face resolution, manifests, staging, verified download jobs |
| `router_shared/embeddings/uploads.py` | GGUF import, size/path/type checks, artifact registration |
| `router_shared/embeddings/onnx_worker.py` | Isolated pinned FastEmbed/ONNX runtime protocol |
| `router_shared/embeddings/gguf_worker.py` | Managed llama-server process and embedding API adapter |
| `router_shared/embeddings/provider_adapter.py` | Existing provider/model router integration; no separate vendor-key store |
| `router_shared/embeddings/api.py` | OpenAI-shaped embedding endpoint and management routes |
| `router_shared/embeddings/presets.json` | Versioned nonsecret preset defaults; imported/editable through DB/UI |

### 23.3 Knowledge, skills, and repair modules

| Proposed file | Responsibility |
|---|---|
| `router_shared/knowledge/contracts.py` | `4my-rag/1` documents, chunks, collections, results, citations |
| `router_shared/knowledge/repository.py` | SQL persistence and ownership-filtered queries |
| `router_shared/knowledge/ingest.py` | Source validation, hashing, parsing/chunking orchestration |
| `router_shared/knowledge/parsers.py` | Versioned parser registry and safe text/Markdown/PDF/HTML adapters |
| `router_shared/knowledge/chunking.py` | Token-aware segmentation with source offsets and reproducibility |
| `router_shared/knowledge/indexer.py` | Batched embedding/upsert jobs and generation validation |
| `router_shared/knowledge/retrieval.py` | Scope filtering, vector/lexical retrieval, citations, context budget |
| `router_shared/knowledge/reindex.py` | Change detection, generation rebuild, activation and rollback |
| `router_shared/knowledge/bindings.py` | Model/user collection bindings and server-side RAG selection |
| `router_shared/knowledge/api.py` | RAG REST facade and exact document/section retrieval |
| `router_shared/knowledge/vector/base.py` | Narrow vector-store interface and common contract checks |
| `router_shared/knowledge/vector/chroma.py` | Standalone/HTTP Chroma adapter |
| `router_shared/knowledge/vector/qdrant.py` | Shared Qdrant adapter |
| `router_shared/skills/registry.py` | Exact skill manifests, versions, ownership, activation policy |
| `router_shared/skills/loader.py` | Complete selected-version retrieval and size/format validation |
| `router_shared/skills/api.py` | Skill discovery/read/revision endpoints |
| `router_shared/agents/catalog.py` | Role-aware tool manifests and current contract discovery |
| `router_shared/agents/executor.py` | Same-service tool execution with budgets and audit |
| `router_shared/agents/mcp.py` | Tested Streamable HTTP MCP facade and protocol negotiation |
| `router_shared/agents/rest.py` | REST/OpenAPI operations for clients without MCP |
| `router_shared/agents/assistant.py` | Internal chat/session orchestration with on-demand manuals/tools |
| `router_shared/repairs/changesets.py` | Draft/diff/expected-revision validation and scope definition |
| `router_shared/repairs/backups.py` | Managed-file and config backup manifests |
| `router_shared/repairs/validation.py` | Syntax/schema/contract/non-paid test checks |
| `router_shared/repairs/activation.py` | Atomic promotion, verification window, and rollback |

### 23.4 Persistence, UI, and documentation additions

| Proposed file/area | Responsibility |
|---|---|
| `migrations/README.md` | Supported source/target schema versions and rollback limits |
| `migrations/versions/<revision>.py` | Auditable ordered migrations; exact names assigned during implementation |
| `migration_tools/sqlite_to_mysql.py` | Dry-run/copy/reconcile/cutover workflow, not destructive replacement |
| `web/navigation.js` | Shared primary/sub-tab registry, deep links, mobile behavior |
| `web/model-cards.js` | Shared model identity/readiness/install UI |
| `web/job-progress.js` | Real progress/stage/check/X rendering tied to unified events |
| `web/embeddings.js` | Profiles, provider/local selection, downloads/GGUF, fallbacks, tests |
| `web/knowledge.js` | Collections/documents, scope, previews, search, reindex/revisions |
| `web/skills.js` | Versioned skill library and bindings |
| `web/agents.js` | Connector setup, tool discovery, permissions, diagnostics, repairs |
| `web/logs.js` | One log list with category/subcategory tabs and full trace drilldown |
| `web/audio.js` | Separate STT/file transcription/TTS/realtime/music/voice sub-tabs |
| `web/database.js` | First-run DB choice and migration controls |
| `web/storage.js` | Server-root picker, object storage setup, quotas and health |
| `docs/USER_GUIDE.md` | Complete task-oriented UI/client guide |
| `docs/API_CONTRACTS.md` | Implemented endpoint schemas, auth, errors, compatibility versions |
| `docs/AGENT_OPERATIONS.md` | Exact supported tools, permissions, budgets, repair runbooks |
| `docs/ARCHITECTURE.md` | Maintained release-specific descendant of this blueprint |
| `docs/RECOVERY.md` | Tested restore/rollback and offline recovery instructions |
| `tests/shared/` | Cross-build permission, discovery, RAG, embedding, job, and log contract suites |

Do not create all these files as empty placeholders and call the feature delivered. Group closely related files when that makes the first implementation smaller, while retaining clear ownership and test boundaries. Conversely, do not bury the whole design in another multi-thousand-line application module.

## 24. Implementation sequence

### Phase A — protect the working baseline and fix visibility

- Confirm target build/source roots and feature scope with the owner.
- Unify public model discovery, including local STT/TTS/embedding capability slots and URI aliases.
- Implement role-aware admin-all/user-own access across management operations.
- Move existing installation and worker evidence into unified log events.
- Add durable install-state checks and visible progress/check/X behavior.
- Split capability navigation without dropping existing controls.

Exit gate: existing media delivery and provider routes pass regression tests; public lists match the UI; installer failures are visible through normal logs and agent read access.

### Phase B — local and provider embedding service

- Add embedding profiles/contracts and the broker.
- Implement the ONNX preset installer/worker and public embedding model records.
- Add existing-provider embedding routes with local/provider mode selection.
- Add same-contract fallback and drift validation.
- Add GGUF upload/Hugging Face artifact selection with the isolated llama runtime.

Exit gate: single and batched embeddings are valid, identities are stable, no silent truncation/model substitution occurs, downloads survive restart, and ordinary users cannot touch another user's artifacts or system executables.

### Phase C — RAG with two vector adapters

- Implement scoped collections/documents/revisions/chunks/jobs.
- Add Chroma standalone/HTTP and Qdrant shared adapters.
- Add text/Markdown ingestion, token-aware indexing, search, citations, and reindex generations.
- Add UI previews/logs and exact document/section retrieval.
- Bind knowledge to chat routes and expose RAG tools.

Exit gate: private/shared/system isolation, changed-document reindex, failed-reindex rollback, compatible embedding enforcement, and retrieval evidence all pass on both adapters.

### Phase D — client and agent workflows

- Publish the bot's versioned service contract and OWUI integration guide.
- Add selected-skill retrieval and the internal assistant tool executor.
- Add managed repair drafts, backups, tests, activation, and rollback.
- Exercise remote log retrieval and a harmless managed-config repair over HTTPS without SSH.

Exit gate: a regular key cannot cross accounts; an admin key can target all accounts; agent logs identify actor/target; no arbitrary document can issue privileged instructions; unsupported operations are honestly reported.

### Phase E — database/storage migration and HA

- Add setup/migration UI and tested SQLite-to-MySQL transfer.
- Wire shared object storage and cross-node job coordination.
- Validate two router instances using shared data without duplicate inference/indexing jobs.
- Finalize backup/restore and failover procedures.

Exit gate: preserved login/keys/models/media, consistent schema, shared knowledge, usable rollback, and accurate health checks. Do not mark a single Qdrant server plus two routers as full HA without testing its own failure behavior.

## 25. Acceptance tests and release gates

### 25.1 Required automated and integration tests

| ID | Test | Pass condition |
|---|---|---|
| AUTH-01 | Anonymous model lists | Public lists and single public model lookup work without a key; no private content |
| AUTH-02 | Regular-user isolation | Guessed IDs/filters cannot read or change another account, job, document, artifact, or log |
| AUTH-03 | Admin cross-account | Any valid admin router key can target permitted management operations across accounts |
| AUTH-04 | Revocation/role changes | Revoked key/demoted role loses access promptly |
| AUTH-05 | Shared knowledge | Read-only grant never permits write/reindex/delete or access to another collection |
| ROUTE-01 | URI aliases | Root, `/api`, nested mounts, stripped and preserved upstream paths all work |
| ROUTE-02 | Route collisions | `api`, `v1`, `audio`, and other reserved paths are not mistaken for provider slugs |
| ROUTE-03 | Browser GET | Models/media remain API/media responses; only landing navigation redirects |
| CAT-01 | Catalog parity | UI/API/agent lists agree on IDs, capabilities, installation and readiness |
| CAT-02 | Health cost | Repeated model/health GETs create no downloads, provider jobs, or paid requests |
| JOB-01 | Duplicate clicks | One job ID and one download/install effect |
| JOB-02 | Progress accuracy | Percent uses real denominator; unknown phases show activity/stage |
| JOB-03 | Restart during install | State reconciles as resumable/interrupted; no false ready state |
| JOB-04 | Concurrent inference | Installation does not kill an active unrelated engine job |
| EMB-01 | Local inference | Correct count/order/dimensions; finite nonzero vectors for meaningful probes |
| EMB-02 | Batch/single parity | Numerically compatible results within declared tolerance |
| EMB-03 | Model identity | Artifact/runtime/config changes produce a distinct or revalidated contract |
| EMB-04 | Compatible fallback | Approved equivalent route works; selected route and reason logged |
| EMB-05 | Incompatible fallback | Same-length different model is rejected or uses a separately complete matching index |
| EMB-06 | Privacy fallback | Local-only content is never sent to a remote route |
| EMB-07 | Token/size limits | No hidden truncation; unsupported token IDs/dimensions return explicit errors |
| EMB-08 | GGUF validation | Unsupported/corrupt/non-embedding upload fails safely without losing current model |
| EMB-09 | Provider mapping | Embedding-capable route from a newly registered provider can be selected without core routing edits |
| RAG-01 | Ingest lifecycle | Original, extraction, chunks, vectors, generation, and trace are linked |
| RAG-02 | ACL-before-return | Private vector hits cannot leak text, metadata, or source links |
| RAG-03 | Changed source | New content produces a new document/index revision; unchanged content avoids duplicate work |
| RAG-04 | Failed reindex | Last complete index remains usable; failure visible in Logs |
| RAG-05 | Model switch | New embedding model uses a rebuilt matching index before activation |
| RAG-06 | Deletion/revocation | Stale index/caches cannot reveal deleted or revoked content |
| RAG-07 | Long documents | Token-aware chunks cover the source with traceable offsets and no accidental tail loss |
| RAG-08 | Retrieval evidence | Exact returned context, source revisions, and citations match the model input |
| RAG-09 | Adapter parity | Chroma and Qdrant pass the same scope/revision/deletion contracts |
| SKILL-01 | On-demand loading | Irrelevant enabled skills do not inflate every prompt |
| SKILL-02 | Exact version | Selected operational skill loads completely and records content hash/version |
| IMB-01 | Edit metadata | Source and target MP/aspect/dimensions match measured/requested values |
| IMB-02 | Generation isolation | No source metadata or previous image is injected into a source-free generation |
| IMB-03 | Reference selection | Image 2 aspect selection measures image 2, not a global previous image |
| IMB-04 | Instruction boundary | Proxy-only metadata remains separate from selected reconstruction instructions |
| LOG-01 | Unified trace | Installer, worker, RAG, provider, and agent failures appear in common log/API queries |
| LOG-02 | Redaction | Tokens/cookies/provider keys/raw binary absent from ordinary trace exports |
| LOG-03 | Cursor replay | Event reconnect resumes without losing or endlessly duplicating entries |
| LOG-04 | Time display | UTC storage and chosen display timezone are consistent |
| MEDIA-01 | Original retention | One provider original retained; derived delivery metadata recorded without duplicate previews |
| MEDIA-02 | Lightbox | Image/audio/video opens inline and supports authorized download |
| MEDIA-03 | Edit handoff | Artifact owner/model/provider/settings reach the correct edit playground |
| DEL-01 | Slow provider | One accepted job is polled through long processing without paid resubmission |
| DEL-02 | Disconnect | Completed result survives client disconnect; transport and app receipt stay distinct |
| DEL-03 | Passthrough | Original bytes/hash preserved except requested transport representation |
| AGENT-01 | MCP/REST parity | Same operation produces equivalent policy and evidence through both facades |
| AGENT-02 | Repair rollback | Failed managed change restores the previous known-good revision |
| AGENT-03 | Prompt injection | Retrieved docs/logs cannot authorize tools, reveal secrets, or cross accounts |
| AGENT-04 | Paid budget | Explicit budget respected; no more than four authorized generation attempts per run |
| DB-01 | Migration | Users/keys/accounts/models/metadata survive SQLite-to-MySQL transfer |
| DB-02 | Multi-node jobs | Leases prevent duplicate processing; interrupted worker recovery is idempotent |
| UI-01 | Tab clarity | STT/TTS/transcribe/music and image operations are distinct visible workflows |
| UI-02 | Mobile usability | Active navigation, copy IDs, progress, logs, and media remain usable on a phone |
| PKG-01 | Complete archive | All required files present; no credentials, databases, private media, models, or caches |
| PKG-02 | Version consistency | UI/health/manifest/docs identify the same release tag |
| PKG-03 | Storage discipline | Development caches never fall back to C: or NextCloud release folders |

### 25.2 Human acceptance examples

- “Install the local embedding model”: the selected card shows progress, then a verified checkmark; its ID appears in the public model list and the install trace appears under Logs > Installations.
- “This machine is too small”: select a registered embedding provider or another private embedding server, test it, and bind a collection without installing local weights.
- “Use this GGUF”: upload safely, inspect metadata, pick an appropriate worker, validate, and obtain a distinct stable embedding model ID.
- “Share this manual with my bot and OWUI”: grant the intended accounts, use the same retrieval service, and see consistent source revisions/citations in both clients.
- “I changed the document”: reindex only the changed document; the old working revision remains available until the new one validates.
- “What failed on my remote router?”: an authorized agent reads a unified trace over HTTPS without SSH, sees the stage and exact sanitized payload, and proposes a recoverable correction.
- “Why did you send this IMB text?”: the trace shows measured metadata, the selected skill/version, and the actual final provider prompt separately.

## 26. Agent operating procedures

### 26.1 Starting work on this project

1. Read the latest user messages and consent status. Do not treat a blueprint as blanket authorization.
2. Read the document revision and baseline roots. Identify the actual requested application/version, not just the current shell directory.
3. Inspect current file hashes/diff and deployed version. User changes belong to the user.
4. Record which requirements and acceptance tests this change addresses.
5. Make the smallest coherent additive change in the correct source roots after consent.
6. Update revision tags and release notes with the implemented behavior, not aspirational features.
7. Verify in proportion to risk and produce a complete reusable package only after tests pass.

### 26.2 Diagnosing missing models

Check the exact public base path and build. Compare public unified, capability-filtered, provider-filtered, and authenticated catalogs. Confirm registry/route precedence before assuming the model package is missing. Distinguish provider definition, provider account, installed model artifacts, running worker, and successful test. Never “fix” discovery by returning fake ready records.

### 26.3 Diagnosing embedding/retrieval failures

Read collection contract, active generation, last index job, model identity, and a small authorized retrieval trace. Check dimensions, finite values, normalization/pooling/prefixes, tokenizer/window, and query/index model agreement. Inspect source extraction and chunk coverage before replacing the model. Changing a model requires a rebuild or matching alternate index, not an unlogged fallback.

### 26.4 Diagnosing media delivery

Correlate inbound request, provider job ID, terminal result, artifact fetch, transformation, response send, disconnect, and optional receipt. If the provider already produced an artifact, recover/deliver that artifact rather than paying to generate it again. Check gateway timeouts and response size/transfer behavior; do not claim that a keepalive socket setting overrides every proxy timeout.

### 26.5 Maintaining this blueprint

Update the document version when architecture or public contracts materially change. Keep a changelog, verified baseline revisions, complete file inventory, known gaps, and tests. Preserve previous document revisions. Maintain exact agent procedures as retrievable sections, and embed only appropriate sanitized documentation into system knowledge after approval.

## 27. Requirements traceability

| Requirement | Design location | Acceptance examples |
|---|---|---|
| Keep working 15 behavior and add to 16 | 0, 2, 3, 24 | Existing route regression suite and PKG-02 |
| Local embeddings first | 1, 9, 10 | EMB-01, JOB-01 |
| Any capable registered provider can supply embeddings | 8, 9, 11 | EMB-09 |
| Underpowered host and safe fallback | 9, 11 | EMB-04/05/06 |
| Hugging Face downloads and uploaded GGUF | 10 | EMB-08, PKG-03 |
| Familiar OWUI-compatible RAG options | 1, 12, 14 | RAG-09, client integration test |
| Shared bot/OWUI knowledge | 13, 14 | RAG-02/08, AUTH-05 |
| User/system levels | 5, 13, 15 | AUTH-02/03/05 |
| Reindex changed content and inspect logs | 13, 15, 18 | RAG-03/04/05, LOG-01 |
| Skills/manuals/IMB fetched when needed | 16, 17 | SKILL-01/02, IMB-01/04 |
| Any admin router key for agents | 5, 17 | AUTH-03, AGENT-01 |
| User read/write own account, admin all | 5 | AUTH-02/03/04 |
| Clear tabs/sub-tabs and visible state | 4, 20 | UI-01/02, CAT-01 |
| Progress/check/X and unified installation logs | 4, 10, 18 | JOB-01/02/03, LOG-01 |
| Keyless model lookup and outside-in health | 6 | AUTH-01, CAT-02 |
| Model learns once after usable success | 8 | Unique-profile/idempotency regression |
| Schema-driven playground, no repeated manual builder | 4, 8 | Model-selected UI and MEDIA-03 |
| Logs accessible remotely without SSH | 17, 18 | AGENT-01 and HTTPS diagnostic test |
| Backups before agent modifications | 17, 22 | AGENT-02 |
| Original media, one log list, inline players | 18, 19 | MEDIA-01/02 |
| Long polling, no duplicate paid generations | 19 | DEL-01/02, AGENT-04 |
| All normal settings in GUI; query wins | 7 | Effective-setting provenance matrix |
| SQLite/MySQL setup/migration, shared storage | 21, 22 | DB-01/02 |
| Detailed ground-up agent/file blueprint | Entire document and 29 | Inventory coverage and document validation |

## 28. Sources and evidence

### 28.1 Current local source evidence

The inventory in section 29 records the inspected file hashes and responsibilities. Main evidence anchors:

- v15 `tank_modules/17_routes.py`: public/authenticated model discovery branches, provider catch-all routes, local audio dispatch, health, direct image/audio handling.
- v15 `control_plane/router.py`: account authentication and model catalog augmented with local audio.
- Both `local_audio.py`, `local_audio_worker.py`, and `web/local-audio.js`: installer markers/log files, local model list, isolated engine calls, and current mixed UI layout.
- Both `agent_api.py` and MCP code: existing operation allowlists and authenticated facades.
- v16 `tank_v16/entities.py`, `database.py`, `settings.py`: current schema and SQL lifecycle.
- v16 `agent_contracts.py`, `model_builder.py`, `provider_profiles.py`: restricted draft/test/activation and profile revision boundaries.
- v15 `tank_modules/11_geometry_prompt.py` and `13_plan.py`; v16 `request_controls.py`: current measured geometry, prompt controls, and metadata behavior.
- Release notes and README files are context, not a substitute for source/runtime verification; stale instructions are recorded as gaps.

### 28.2 Official external references checked on 2026-09-27

These references establish compatibility facts, not endorsement of every possible deployment. Recheck them before selecting concrete dependency versions.

1. [Open WebUI environment configuration](https://docs.openwebui.com/reference/env-configuration/) — vector backend choices/defaults, local-versus-server storage, embedding configuration.
2. [Open WebUI RAG](https://docs.openwebui.com/features/chat-conversations/rag/) — external knowledge support and query/index embedding agreement.
3. [Open WebUI tools](https://docs.openwebui.com/features/extensibility/plugin/tools/) — MCP/OpenAPI tool connection options.
4. [FastEmbed project](https://github.com/qdrant/fastembed) — lightweight ONNX runtime and CPU operation.
5. [FastEmbed supported models](https://qdrant.github.io/fastembed/examples/Supported_Models/) — supported initial model choices and dimensions.
6. [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) — model identity, output shape, and input-window limitations.
7. [Hugging Face download guide](https://huggingface.co/docs/huggingface_hub/guides/download) — revision-pinned and selective artifact downloads.
8. [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) — native embedding runtime endpoints and pooling distinction.
9. [OpenAI create embeddings reference](https://developers.openai.com/api/reference/python/resources/embeddings/methods/create) — wire-field conventions.
10. [OpenAI embedding guide](https://developers.openai.com/api/docs/guides/embeddings) — request/result shape context.
11. [MCP Streamable HTTP transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) — transport/version/JSON-RPC requirements.

The OpenAI Docs skill was used only to verify API compatibility references. It did not select a paid provider or authorize API execution. Historical project memory reinforced SDK-first integration and visible revision tagging; current behavior is grounded in the inspected source and dated observations above.

## 29. Complete current-file inventory

The detailed inventory tables follow. SHA-256 values describe the files inspected for this blueprint and can be used to detect a different starting point before future edits. A matching hash establishes file identity, not successful execution or security review.

### 29.1 v15.32 source and documentation — 70 files

Root: `Z:\Downloads\Backup\Tank-v15.31-delivery-repair`. Paths below are relative to that root.

| File | Lines / bytes | Responsibility and maintenance boundary |
|---|---:|---|
| `AGENT_API.md` | 98 / 5064 | Existing agent REST/MCP usage guide and operation examples. Must be updated from the implemented tool catalog when RAG, embeddings, installations, or role semantics change. |
| `agent_api.py` | 106 / 7502 | Allowlisted REST agent facade: authenticates, maps named operations to existing endpoints, forwards identity/session context, and returns results. Integration point for shared service operations, not arbitrary URLs. |
| `client_receipts.py` | 59 / 2703 | Signed client-receipt support. Keeps explicit application acknowledgement distinct from server-side transmission evidence; preserve token validation and request binding. |
| `dashboard.py` | 2191 / 125153 | Legacy dashboard SQL, request logs, learned route/schema/catalog records, operational settings and older HTML console. Its learned route_profiles are separate from control-plane model_profiles; bridge this explicitly. |
| `delivery_audit.py` | 83 / 4249 | ASGI response-transport evidence: response status, byte counts, send completion, disconnect/error timing. Must not be relabeled as proof of application decoding. |
| `image_core.py` | 237 / 7497 | Locked image geometry/contract helpers, including aspect and pixel-budget logic. Protect with regression tests; do not move reconstruction instruction text into this core. |
| `image.py` | 146 / 4961 | Compatibility entry point and ordered executable module loader. BASE_MODULE_MANIFEST and FINAL_MODULE_MANIFEST compose runtime/provider/routes in one namespace; order and reload semantics are critical. |
| `launcher.py` | 126 / 4110 | Application launcher and child supervision/restart behavior. Keep startup failures visible, prevent uncontrolled dependency/restart loops, and preserve the service's existing entry point. |
| `local_audio_worker.py` | 86 / 4042 | Isolated native audio execution process for Moonshine STT/TTS and optional Pocket TTS. Exchanges structured jobs/results with the host; model downloads/load state must join unified events. |
| `local_audio.py` | 364 / 23376 | Local model/settings/voice registry, package installation thread, worker lifecycle, format conversion, private voice storage, and audio HTTP handlers. Main target for durable jobs and truthful model readiness. |
| `mcp_http.py` | 71 / 4672 | Shared authenticated MCP JSON-RPC/Streamable-HTTP-style facade and origin/protocol checks. The v16 application also has its own specialized MCP route; avoid registering competing handlers. |
| `mount_path.py` | 28 / 1166 | Configured URL mount normalization and ASGI path stripping. Used with frontend base-path support; keep deployment mounts separate from client API aliases. |
| `operational_settings.py` | 62 / 3872 | Typed operational setting definitions/defaults/environment mappings and validation for output/compression/deadline controls. Extend the registry rather than hiding new settings in unrelated constants. |
| `provider_json.py` | 145 / 4885 | Restricted provider-object parser for strict JSON and supported legacy shorthand. Preserves nested values without evaluating Python or arbitrary expressions. |
| `README.md` | 595 / 23897 | Large cumulative user/deployment guide with historical behavior and tags. Audit older sections against current release constants; do not treat every old claim as current implementation. |
| `RELEASE-v15.32.md` | 106 / 6116 | Current baseline release summary, local audio setup, delivery boundaries and upgrade cautions. Future revisions must explicitly separate newly tested features from outstanding gaps. |
| `requirements.txt` | 13 / 198 | Application dependency declarations. Broad minimum versions are not a reproducible lock; concrete release constraints and optional model runtimes need separate tested manifests. |
| `start.sh` | 22 / 649 | Linux launcher that resolves the package root, optionally creates/selects a virtual environment, and runs launcher.py. Runtime/cache destinations and prerequisite failures must remain clear. |
| `UPGRADE-v15.30.md` | 21 / 1198 | Historical upgrade notes for the agent-router revision. Retain for migration context, not as the current feature checklist. |
| `UPGRADE-v15.31.md` | 59 / 3591 | Historical delivery-repair upgrade notes and operational changes. Retain for identifying earlier compatibility behavior. |
| `control_plane/__init__.py` | 8 / 185 | Exports/constructs the v15 control-plane singleton and version boundary used by the modular host. |
| `control_plane/app.py` | 1360 / 65838 | Control-plane composition, session authorization, management APIs, media retention and local-audio/agent integration. Large role-scoped surface requiring cross-account policy audit. |
| `control_plane/database.py` | 1450 / 67543 | SQLite users, sessions, router keys, provider definitions/accounts, model profiles, service settings, audit/capture and artifact records. Needs a deliberate persistence adapter/migration for MySQL. |
| `control_plane/module_manager.py` | 97 / 4109 | Administrator-managed providers/custom and extensions file listing/read/write/delete with path constraints, syntax/JSON checks and backups. Not an unrestricted filesystem editor. |
| `control_plane/router.py` | 561 / 22740 | Router-key authentication, owned profile resolution/catalog, generic provider forwarding, polling and query assembly. Local audio is currently added to its authenticated catalog. |
| `control_plane/security.py` | 142 / 4362 | Password/session/key primitives and Fernet-backed credential/artifact encryption. Preserve key material and hashing compatibility across migrations; old bootstrap helpers do not authorize a token-based setup redesign. |
| `control_plane/services.py` | 255 / 10611 | Manager for fixed legacy local services, including faster-whisper and Edge TTS lifecycle/install status. Consolidate visibility with the newer local-audio registry without pretending all engines are installed. |
| `providers/00_defaults.py` | 53 / 2469 | Built-in provider names/URLs/default metadata consumed by the modular runtime. Defaults are not user credentials or evidence of active provider accounts. |
| `providers/huggingface.py` | 442 / 16852 | Hugging Face provider integration/catalog/schema and inference handling in the v15 shared namespace. Keep remote catalog records distinct from locally downloaded embedding artifacts. |
| `providers/replicate.py` | 1032 / 48618 | Replicate-specific SDK/HTTP translation, model/schema behavior, asynchronous job handling and output normalization hooks. Preserve established paid-job identity and polling semantics. |
| `providers/venice.py` | 219 / 10069 | Venice-specific request/response adaptation and provider controls. Extend model-specific behavior through schema/profile data before changing core routes. |
| `providers/wavespeed.py` | 912 / 42727 | WaveSpeed transport/schema/payload/polling logic. Regression-test default asynchronous operation, long provider deadlines and no duplicate accepted submissions. |
| `providers/custom/README.md` | 20 / 786 | Managed provider-extension documentation. Explains the custom-provider area rather than another application route per model. |
| `services/whisper_service.py` | 208 / 6952 | Legacy standalone faster-whisper transcription service. An actual STT implementation distinct from Moonshine; must be registered and tested before being shown as ready. |
| `services/whisper-requirements.txt` | 4 / 73 | Separate dependency set for the legacy faster-whisper service. Keep optional dependencies out of the base router install unless that engine is selected. |
| `skills/image-proxy-controller-v2.md` | 287 / 15270 | Bundled client-facing image control skill text. It is not a required server runtime dependency, an executable provider, or an automatic authorization source. Preserve/hash before any future revision. |
| `tank_modules/00_runtime.py` | 98 / 3483 | Runtime imports and dependency preparation shared by subsequent exec-loaded modules. Broad startup behavior needs caution when adding optional embedding packages. |
| `tank_modules/01_settings.py` | 108 / 5578 | Legacy human-readable runtime constants/defaults and version tags. Source of settings that must be inventoried into GUI/DB controls rather than left as hidden file edits. |
| `tank_modules/02_logging.py` | 127 / 5663 | Log redaction, formatter and raw inbound-capture support. Integrate events without leaking secrets/base64 or turning raw captures into shared knowledge. |
| `tank_modules/03_app.py` | 108 / 4455 | FastAPI app composition, executors, operational-setting application, thread budgets, retention background work and lifespan. Shared feature mounting belongs at a controlled composition boundary. |
| `tank_modules/04_geometry_contract.py` | 30 / 1948 | Compatibility bindings to the locked image geometry contract. Do not duplicate or subtly change cap/aspect semantics during RAG work. |
| `tank_modules/05_openai_contract.py` | 104 / 5101 | Client/proxy control-key boundary and no-cache response behavior. Keeps proxy-only controls out of provider payloads. |
| `tank_modules/06_middleware.py` | 119 / 4073 | Reverse-proxy/header visibility and normalization of client-appended endpoint shapes. Test alongside explicit mount/alias routing to avoid path ambiguity. |
| `tank_modules/07_parsing.py` | 106 / 2892 | Dimension, resolution, ratio, safe JSON and extra-parameter parsing helpers used by request/geometry planning. |
| `tank_modules/08_prompt_controls.py` | 480 / 19065 | Dash/brace controls, restricted prompt JSON, aspect cues and prompt override parsing. Preserve explicit controls and original prompt text through later transformations. |
| `tank_modules/09_image_io.py` | 437 / 17031 | Image MIME/byte/base64/URL handling, format conversion, metadata, temporary output URLs/cache, dimensions and source collection. Preserve original versus delivered representation. |
| `tank_modules/10_request_ingest.py` | 953 / 39026 | Request-body/form/query parsing; provider/skill controls; profile/default application; image-key and output policy construction. Important override-provenance and security boundary. |
| `tank_modules/11_geometry_prompt.py` | 282 / 11260 | Measured source/target geometry, image reference records and current fenced Markdown IMB serialization. Metadata generation must remain separate from selected reconstruction instructions. |
| `tank_modules/12_output_normalization.py` | 423 / 17271 | Provider image results adapted to client output/transport policy. Trace conversion time/errors and never equate response construction with client receipt. |
| `tank_modules/13_plan.py` | 771 / 34347 | Combines parsed inputs, effective controls, geometry and IMB decisions into provider plans; also includes in-flight edit identity guards. Prevent stale request/image reuse. |
| `tank_modules/14_provider_common.py` | 1020 / 41930 | Provider driver registry, prompt/skill/query overlays, schema validation/geometry retries, polling limits, transport selection and source/output checks. Primary shared provider adaptation helpers. |
| `tank_modules/15_audio_common.py` | 498 / 21057 | Remote/provider audio input collection, schema-derived speech/transcription payloads, SDK argument mapping, output byte extraction and ASR result formatting. |
| `tank_modules/16_request_execution.py` | 515 / 22066 | Image/audio execution orchestration, request fingerprinting, in-flight edit coordination, query-route compatibility and final result flow. |
| `tank_modules/17_routes.py` | 973 / 44226 | HTTP routes, public/authenticated/provider catalogs, inference dispatch, local audio entry points, health/media/unknown-request capture and listener setup. Fix exact route aliases before provider catch-alls. |
| `tests/test_agent_router.py` | 42 / 2302 | Agent/router regression coverage. Extend with admin-cross-account, regular-user isolation, tool-manifest parity, and new service operations. |
| `tests/test_control_plane.py` | 570 / 24954 | Control-plane persistence/auth/profile/service/management test coverage. Critical location for account ownership, migration and admin-targeted access regressions. |
| `tests/test_delivery_media.py` | 88 / 4289 | Retained/normalized media behavior tests. Extend with original-only retention, deduplication, signed access, and model-aware playground handoff. |
| `tests/test_delivery_transport.py` | 78 / 3719 | Response transmission/disconnect evidence tests. Keep provider success, transport completion, and client receipt assertions distinct. |
| `tests/test_local_audio_receipts.py` | 162 / 8274 | Local audio/receipt integration regression tests, including mocked engine boundaries. Additional real installation/model-file validation is required for new runtime releases. |
| `tests/test_locked_contract.py` | 1524 / 60098 | Extensive locked image/control/geometry/provider-contract regression suite. Must remain green while shared services are added; not replaced by RAG-only tests. |
| `tests/test_release_regressions.py` | 99 / 4854 | Release-specific compatibility tests. Add reproductions for public audio discovery, API alias collisions, and installed-versus-ready state. |
| `web/app.js` | 1389 / 81108 | Main browser application behavior, API calls, navigation and resource workflows for this release line. Move toward a shared tab/capability registry while preserving existing actions. |
| `web/control-room.css` | 61 / 4633 | Compact modern console styling shared across releases. Preserve the chosen visual language while making category and subcategory navigation explicit. |
| `web/delivery.css` | 18 / 1457 | Delivery/log/media UI styling. Keep transport-evidence labels readable and avoid a separate duplicate log presentation. |
| `web/index.html` | 476 / 32780 | Browser shell and main view containers. Version display, visible navigation and deep-link targets must match the corresponding JavaScript and backend capabilities. |
| `web/local-audio.js` | 126 / 10794 | Current shared mixed audio UI: engine settings, install actions, voices, speech preview, file transcription and diagnostic disclosure. Replace hidden placement with clear capability tabs. |
| `web/media-viewer.js` | 85 / 5389 | Shared media preview/lightbox, response/detail helpers and browser receipt integration. Central point for original-media download and edit handoff. |
| `web/mount-path.js` | 16 / 830 | Frontend public-mount handling for fetches, links and forms. Must use the same canonical base rules as server discovery, MCP and signed media URLs. |
| `web/operational-settings.js` | 39 / 3328 | GUI for schema-driven operational controls. Extend grouped settings with effective-value provenance and explicit restart/reindex notices. |
| `web/styles.css` | 367 / 22351 | Release-specific base stylesheet. v15 has more legacy styling; v16 layers on shared styling. Avoid changing layout in one build without mobile checks in both. |

### 29.2 v16.12 source and documentation — 62 files

Root: `Z:\Downloads\Backup\Tank-v16.11-delivery-repair`. Paths below are relative to that root.

| File | Lines / bytes | Responsibility and maintenance boundary |
|---|---:|---|
| `.env.example` | 17 / 873 | Nonsecret example startup configuration. Current setup uses environment-based connection/mount options; target GUI must manage the necessary protected bootstrap locator. |
| `AGENT_API.md` | 98 / 5064 | Existing agent REST/MCP usage guide and operation examples. Must be updated from the implemented tool catalog when RAG, embeddings, installations, or role semantics change. |
| `agent_api.py` | 112 / 8475 | Allowlisted REST agent facade: authenticates, maps named operations to existing endpoints, forwards identity/session context, and returns results. Integration point for shared service operations, not arbitrary URLs. |
| `client_receipts.py` | 59 / 2703 | Signed client-receipt support. Keeps explicit application acknowledgement distinct from server-side transmission evidence; preserve token validation and request binding. |
| `delivery_audit.py` | 83 / 4249 | ASGI response-transport evidence: response status, byte counts, send completion, disconnect/error timing. Must not be relabeled as proof of application decoding. |
| `image.py` | 12 / 340 | Thin executable entry point calling tank_v16.app.create_app and starting the server when launched directly. Keep compatibility with installed image:app service definitions. |
| `import_v15.py` | 99 / 6275 | v15 import utility. Treat as a specific migration helper, not proof of a complete bidirectional SQLite/MySQL migration or fully shared schema. |
| `local_audio_worker.py` | 86 / 4042 | Isolated native audio execution process for Moonshine STT/TTS and optional Pocket TTS. Exchanges structured jobs/results with the host; model downloads/load state must join unified events. |
| `local_audio.py` | 364 / 23376 | Local model/settings/voice registry, package installation thread, worker lifecycle, format conversion, private voice storage, and audio HTTP handlers. Main target for durable jobs and truthful model readiness. |
| `mcp_http.py` | 71 / 4672 | Shared authenticated MCP JSON-RPC/Streamable-HTTP-style facade and origin/protocol checks. The v16 application also has its own specialized MCP route; avoid registering competing handlers. |
| `mount_path.py` | 28 / 1166 | Configured URL mount normalization and ASGI path stripping. Used with frontend base-path support; keep deployment mounts separate from client API aliases. |
| `operational_settings.py` | 62 / 3872 | Typed operational setting definitions/defaults/environment mappings and validation for output/compression/deadline controls. Extend the registry rather than hiding new settings in unrelated constants. |
| `provider_json.py` | 145 / 4885 | Restricted provider-object parser for strict JSON and supported legacy shorthand. Preserves nested values without evaluating Python or arbitrary expressions. |
| `README.md` | 102 / 5127 | Current and historical usage/deployment guide. Contains Windows launcher guidance that must be checked against packaged files; do not repeat absent-file instructions. |
| `RELEASE-v16.12.md` | 116 / 6866 | Baseline feature summary and explicit limits for audio, provider workspace, SQL configuration, media and delivery. Reference for release-specific verified versus missing behavior. |
| `RELEASE.json` | 12 / 716 | Machine-readable release metadata. Keep aligned with package version, web tag, health response and exact file/dependency manifests. |
| `requirements.txt` | 12 / 193 | Application dependency declarations. Broad minimum versions are not a reproducible lock; concrete release constraints and optional model runtimes need separate tested manifests. |
| `start.sh` | 5 / 186 | Minimal Linux shell entry point launching image.py with the selected Python. Does not itself provide the complete first-run environment/dependency/DB setup wizard. |
| `UPGRADE-v16.10.md` | 48 / 2587 | Historical upgrade guidance for the prior agent-router line. Preserve as migration context without treating it as current runtime verification. |
| `skills/image-proxy-controller-v2.md` | 287 / 15270 | Bundled client-facing image control skill text. It is not a required server runtime dependency, an executable provider, or an automatic authorization source. Preserve/hash before any future revision. |
| `tank_v16/__init__.py` | 3 / 99 | Package version constant; current baseline v16.12-control-audio. Update centrally and verify UI/API consistency when releasing. |
| `tank_v16/agent_contracts.py` | 164 / 11479 | Versioned restricted provider/route drafts, validation, bounded confirmed tests and add-only activation. Rejects executable code and embedded credentials in declarative contracts. |
| `tank_v16/app.py` | 2554 / 136017 | Main application/service composition and a large management/inference/UI/MCP route surface. Integrate shared services additively and audit route precedence plus owner/admin filtering. |
| `tank_v16/audit.py` | 471 / 18871 | Sanitization, durable request/event audit and live event broker. Foundation for common event categories, cursor replay, RAG/install traces and safe diagnostic exports. |
| `tank_v16/client_output.py` | 24 / 1554 | Client delivery overrides and output option resolution from route/request settings. Query settings take priority within validated proxy controls. |
| `tank_v16/database.py` | 58 / 1725 | SQLAlchemy engine/session lifecycle and JSON helpers; initialize currently calls metadata.create_all. Needs versioned migrations, not reliance on table creation alone. |
| `tank_v16/entities.py` | 276 / 15452 | Current record definitions: users, accounts/keys/access, providers/catalog, profiles/revisions/schemas, requests/events/media, drafts, helper and operational/runtime settings. Existing table names use tank16_. |
| `tank_v16/internal_assistant.py` | 52 / 1422 | Route-draft creation and a restricted helper boundary description. Not a complete embedded chat/agent/retrieval runtime. |
| `tank_v16/media.py` | 344 / 15912 | Encrypted optional retention and media candidate extraction/walking for image/audio/video. Extend original identity, shared storage and controlled edit/download handoff. |
| `tank_v16/model_builder.py` | 244 / 12241 | Restricted schema/sample-code interpretation, field extraction and route-config construction. Sample code is parsed, not executed as arbitrary provider Python. |
| `tank_v16/provider_profiles.py` | 375 / 14357 | Profile identity/signatures, serialization, defaults, revisions, route resolution and account ownership helpers. Enforce idempotent first-success learning and explicit admin-target access. |
| `tank_v16/provider_registry.py` | 99 / 3539 | Idempotent built-in provider-definition seeding for Hugging Face, Local Edge TTS, Local Whisper, Replicate, Venice and WaveSpeed. Does not import provider secrets or prove engine readiness. |
| `tank_v16/request_controls.py` | 447 / 18339 | Prompt/skill JSON envelope parsing, aspect/megapixel controls, source dimensions and prepared provider request geometry. Preserve explicit controls and measured metadata contracts. |
| `tank_v16/request_ingest.py` | 206 / 7680 | Inbound JSON/form/attachment capture, safe schema summaries, attachment-aware endpoint selection and capability inference. |
| `tank_v16/runtime.py` | 114 / 4573 | DB-backed live operational policy, timeout/poll/retention settings and initial config. Extend with the shared settings registry instead of parallel undocumented knobs. |
| `tank_v16/security.py` | 125 / 4375 | Password hashing, sessions, router-key identity/fingerprints and encrypted secrets. Basis for role/ownership enforcement; preserve master-key continuity across nodes. |
| `tank_v16/settings.py` | 118 / 4113 | Startup environment/data/DB/mount/deadline configuration and master-key loading. Target first-run GUI must manage bootstrap data safely without requiring manual config editing. |
| `tank_v16/transports.py` | 501 / 24381 | Generic provider HTTP request construction, target validation, single-submit asynchronous polling, result interpretation and client normalization. Do not put knowledge ACL or embedding model selection here. |
| `tank_v16/providers/__init__.py` | 5 / 217 | Provider transport package boundary and exports. Keep extensions behind defined contracts. |
| `tank_v16/providers/contracts.py` | 27 / 801 | Transport/dispatch context contracts connecting registered provider implementations to routing services. |
| `tank_v16/providers/huggingface.py` | 62 / 3726 | Hugging Face-specific provider transport adapter for the generic router. Local model downloads/ONNX/GGUF belong to separate embedding artifact/runtime services. |
| `tank_v16/providers/README.md` | 11 / 587 | Provider transport extension documentation for the v16 package. |
| `tests/test_agent_router.py` | 156 / 9477 | Agent/router regression coverage. Extend with admin-cross-account, regular-user isolation, tool-manifest parity, and new service operations. |
| `tests/test_control_audio_release.py` | 116 / 6782 | Control/audio-release integration coverage, including recently added console/audio/mount/provider behavior. Extend for model-list and install-state parity. |
| `tests/test_delivery_media.py` | 80 / 3959 | Retained/normalized media behavior tests. Extend with original-only retention, deduplication, signed access, and model-aware playground handoff. |
| `tests/test_delivery_transport.py` | 55 / 2532 | Response transmission/disconnect evidence tests. Keep provider success, transport completion, and client receipt assertions distinct. |
| `tests/test_local_audio_receipts.py` | 162 / 8274 | Local audio/receipt integration regression tests, including mocked engine boundaries. Additional real installation/model-file validation is required for new runtime releases. |
| `tests/test_release_regressions.py` | 60 / 3054 | Release-specific compatibility tests. Add reproductions for public audio discovery, API alias collisions, and installed-versus-ready state. |
| `tests/test_v16.py` | 571 / 24412 | Main v16 database/router/provider/profile/security/application regression tests. Add migrations, admin-target ownership and shared feature compatibility without deleting current coverage. |
| `web/app.js` | 527 / 64336 | Main browser application behavior, API calls, navigation and resource workflows for this release line. Move toward a shared tab/capability registry while preserving existing actions. |
| `web/control-room.css` | 61 / 4633 | Compact modern console styling shared across releases. Preserve the chosen visual language while making category and subcategory navigation explicit. |
| `web/delivery.css` | 18 / 1457 | Delivery/log/media UI styling. Keep transport-evidence labels readable and avoid a separate duplicate log presentation. |
| `web/index.html` | 153 / 23334 | Browser shell and main view containers. Version display, visible navigation and deep-link targets must match the corresponding JavaScript and backend capabilities. |
| `web/local-audio.js` | 126 / 10794 | Current shared mixed audio UI: engine settings, install actions, voices, speech preview, file transcription and diagnostic disclosure. Replace hidden placement with clear capability tabs. |
| `web/manifest.webmanifest` | 1 / 175 | Browser app manifest. Name, icons, scope/start URL must remain consistent with the configured public mount and branding. |
| `web/media-viewer.js` | 85 / 5389 | Shared media preview/lightbox, response/detail helpers and browser receipt integration. Central point for original-media download and edit handoff. |
| `web/model-settings.js` | 40 / 4363 | Saved model output/settings/revision controls. Hook embedding/RAG bindings through supported profile contracts, not an unrelated global form. |
| `web/mount-path.js` | 16 / 830 | Frontend public-mount handling for fetches, links and forms. Must use the same canonical base rules as server discovery, MCP and signed media URLs. |
| `web/operational-settings.js` | 39 / 3328 | GUI for schema-driven operational controls. Extend grouped settings with effective-value provenance and explicit restart/reindex notices. |
| `web/router-studio.js` | 81 / 7676 | Provider/model routing and builder UI workflows. Preserve distinction between configuring a model and using it in a playground. |
| `web/service-worker.js` | 4 / 671 | Small browser service-worker lifecycle support. Review caching/mount behavior before using it for any new UI assets; never cache private API responses or stale release shells inadvertently. |
| `web/styles.css` | 10 / 13542 | Release-specific base stylesheet. v15 has more legacy styling; v16 layers on shared styling. Avoid changing layout in one build without mobile checks in both. |

### 29.3 File fingerprints

These full SHA-256 values are source fingerprints captured on 2026-09-27. Do not interpret an unmatched file as disposable; inspect the current diff and preserve user changes.

| Build | File | SHA-256 |
|---|---|---|
| 15 | `AGENT_API.md` | `bb2c9eaccb1249bf1685e4de16457d92f2feb53ec7fa14571e5ec79705642e36` |
| 15 | `agent_api.py` | `7f3f0f0236842745d8456bb6ebfc7f9569007777e9ceb7f5ee8df3a4d70b052e` |
| 15 | `client_receipts.py` | `b6915c8c723633804085583a1ef1fcde14a9dbdca9ec6069f38cdea30185d29d` |
| 15 | `dashboard.py` | `5423b35829074d8024e761a80ff4748fef2ade2e99a17f53a039b39fa7c23264` |
| 15 | `delivery_audit.py` | `f44b4fce33c73b6551b8f898138dfdd194ef8d222ee72a0ce5ad2448efa00c64` |
| 15 | `image_core.py` | `dfd086e880da2fa9cac56e5ed66dd90f18de68c21fa7ef99d9d146dd1c80a9ee` |
| 15 | `image.py` | `85c3b50ae7ac2edd48728cd05d6c028f4dacdd43d937b470a4cf20da6e78d432` |
| 15 | `launcher.py` | `e6b66e0ade377e829fcab66897e10dc0ac658ec7552b59fea917fb7542f1472e` |
| 15 | `local_audio_worker.py` | `2d185d86efd7e1646819c7b49a19218fc9e119295ecfda47588c07f98c003400` |
| 15 | `local_audio.py` | `72ff9a040c43d98e28cec6f393357ac77a7c64d012dd9a29e21b0397208bba7e` |
| 15 | `mcp_http.py` | `91d4bdece7b787343396e2cc0c7afa801effa037ebea8edd7d2b9cc2bd6cfedf` |
| 15 | `mount_path.py` | `54bb8741f2c936220acf2f5588f25e36a6d669590d0b47b42d7c4eea5fe3f243` |
| 15 | `operational_settings.py` | `cbc94f1c5f4a2f046b68b708e8871bf2be2b8756d0a6f87174d4addf1242519b` |
| 15 | `provider_json.py` | `ab37c6cf17f30253b3d342e2e69641b2cd047ec77c0e1f152e8c8ce1f9c86f18` |
| 15 | `README.md` | `0589aa72561c3975f65643833a41f6ee68e86194b3f47aebdb877bc6ea0a6333` |
| 15 | `RELEASE-v15.32.md` | `7560bc53f28e19e5429646cc37d6da3f92dc7e4198eae6c045afb1984b097d3c` |
| 15 | `requirements.txt` | `5ddf9436f36d66e4e7394069cac48e7fd604a847c22e78be011302b5d597566c` |
| 15 | `start.sh` | `8d7c7c0983956be7a5cbb007333732776515e63450564b52325786f59b39cd11` |
| 15 | `UPGRADE-v15.30.md` | `311adcba78b810fdcbc99a3a207eaa7f3bb123f830502e8e588e9f01c0e75b6c` |
| 15 | `UPGRADE-v15.31.md` | `dc9a215b455f12f47399c9d1a59e3b05e5388d7f4c44a23662ac72a19918c560` |
| 15 | `control_plane/__init__.py` | `61bed6d4700d5219b1e23110e86286f7e46e7ef32b1bfe36f77e2ebfb01847c7` |
| 15 | `control_plane/app.py` | `75bc3e68f3b3503b0b66dd6008ddf5e099c5af95981ba982a859a053c15523a4` |
| 15 | `control_plane/database.py` | `050beb7cbcf91a1fd7d7af9e4f3a9fde2d73d628d22f0099ca30494cc1503df6` |
| 15 | `control_plane/module_manager.py` | `aa038a1d0d810b108d1e1804f6533c935f01bb412e2e0a3da3d582940e3b4eb5` |
| 15 | `control_plane/router.py` | `723d06ac8cd38c55d8e7d7a65e98d0b17f529f8200f691c770bc943cb3d0f082` |
| 15 | `control_plane/security.py` | `b0b41b0a65a862a2721d73808d611c375bb57b5e5865058608724f01f063ebe3` |
| 15 | `control_plane/services.py` | `cc53b539874ecffd100a522d992bcbd17af0433c45d10b4592a6e486dfe2b20c` |
| 15 | `providers/00_defaults.py` | `9c77cc777e38d138d27503b0d041386b7d6f4936ce515c056b3508ac761346b0` |
| 15 | `providers/huggingface.py` | `8f2f1b535172f7a07557992dbd8e16ff85221710914ca0dfe037cd7173bd828b` |
| 15 | `providers/replicate.py` | `37a2a260dbc9717f6a01d5edd7840cb3798b128f2e8012a3ca1219fcb957fc62` |
| 15 | `providers/venice.py` | `5fbffccabfdf23ac71b5c543bbb2bf9cc6a33e0b28f4aa8a872913aeaba9a8e7` |
| 15 | `providers/wavespeed.py` | `28673e4817abc1ce2a8d6e9e8a434f2920a14ee0b269753f7309392e41432f78` |
| 15 | `providers/custom/README.md` | `ae64915edccc32bce40e6cc8e12d4c07bc8d15edab1c4aa8d7a497f31704b2f6` |
| 15 | `services/whisper_service.py` | `521c56be7e87a9e028adf1ab4950142ed0c0792f56d899c02d486a2bfa37e9c6` |
| 15 | `services/whisper-requirements.txt` | `9a24a6c0c34ed1ed529050334a394d905c7119ce1dacbacf680b442cf5f68adf` |
| 15 | `skills/image-proxy-controller-v2.md` | `5b5f0c12e1952ad5a8afb9c66129e70a9ab0558fa316233bea527cfd2c374909` |
| 15 | `tank_modules/00_runtime.py` | `3aeddf555ab114e1fdcd63a738bf2cecd53f26ba2c97a84cd1343faf4c293bf4` |
| 15 | `tank_modules/01_settings.py` | `fed6b3cbad62126a9c3789eca101079de3194e333f8b9b476fd498e6b46ac596` |
| 15 | `tank_modules/02_logging.py` | `7cd60c14238c586ce9721f11e568ea4cbb8d07804d554d02c150e6d486b9c4ed` |
| 15 | `tank_modules/03_app.py` | `774cfa10a0996b478d4f035d95b02af6d58a4af353d756948dc141fafff3a179` |
| 15 | `tank_modules/04_geometry_contract.py` | `50c38141524c9b6eacb35cc30e79479a6d0be4d2b23ee5c10b2960a693dc32b3` |
| 15 | `tank_modules/05_openai_contract.py` | `427bfb80100ba0bf4b7c1f7bb3ef57e9d8d353a05896275190b53ed11b38413e` |
| 15 | `tank_modules/06_middleware.py` | `4b9bdec4afe30d9817660d76cf3a129f0b35819b75276d1d5f62033660477bd0` |
| 15 | `tank_modules/07_parsing.py` | `15c570914da4eccbcfe20733afd01811ab315b6ce03e075812780ba971cae3ce` |
| 15 | `tank_modules/08_prompt_controls.py` | `2e34c925cb5c8803845b8d289876e6fd8d3c89ac5cf1a989af189700e856d3f7` |
| 15 | `tank_modules/09_image_io.py` | `2033ca600902283711c4fbe0676719ac15e6d7e463efeadd182a738d1819fb1b` |
| 15 | `tank_modules/10_request_ingest.py` | `d5f4b057c93345e91ac7bd8a07cd3be9ab350d11a76eaacdcf4c75f43c969c2a` |
| 15 | `tank_modules/11_geometry_prompt.py` | `06b325db41ffabf5d604479b378d7ed62b4e02f11ddfe706f6d40d0a89c23263` |
| 15 | `tank_modules/12_output_normalization.py` | `0782ab59fbaa7926911ecb1d6a49854fd32a198bf81928196761b15ef555ca86` |
| 15 | `tank_modules/13_plan.py` | `efaea3eeb648c89ecf29f11a8557d699131874ccaef520d6c5da4efe628c7ae7` |
| 15 | `tank_modules/14_provider_common.py` | `efc74e2f3b747a900be420fe5a948ccf48707413519190c81e60908152b531e5` |
| 15 | `tank_modules/15_audio_common.py` | `518b25c2ca9d8676dba4ca96ec3e4677d29129f2513919a7faeb0c49183010cf` |
| 15 | `tank_modules/16_request_execution.py` | `cfd5ce1f0f825d2365947d313458743f4a3940e6882127b6c60e585209e420f8` |
| 15 | `tank_modules/17_routes.py` | `644c2acf7725cf1e637acef6f63c2e3a5d1a17041d287f7a634e88e74b0e1833` |
| 15 | `tests/test_agent_router.py` | `a9e06c8910dde3c846b2c756c9be6f2eadb9559a84afc0165bff32a1405ab711` |
| 15 | `tests/test_control_plane.py` | `26ebc438bc9e4bb2c03b8a35e67f8094090764df31ce9aa675b3867d3737b833` |
| 15 | `tests/test_delivery_media.py` | `72691a1401ed348b5073cd0571683517346b50d0c09fa5a2d4589d93a1d75583` |
| 15 | `tests/test_delivery_transport.py` | `730d324dbb36c537abd0df4f7c9b286c938201d84e8bebf50e28d3b0e0c15947` |
| 15 | `tests/test_local_audio_receipts.py` | `9a34df19a498b0972a56b58edae8a2efe53d6403d387718fd20a81dba084c5df` |
| 15 | `tests/test_locked_contract.py` | `fdf35ff930ab87923ed16c2fb70476e836718c685562c742b175219fc105f54a` |
| 15 | `tests/test_release_regressions.py` | `51f0c082b5b0c1d0524b481a3eac0ac3b9070c98182e8155eae7c09f5e61e1cc` |
| 15 | `web/app.js` | `810bd8607a7244e81cd9956491aa5f31d71e62c52caa05be2a3731c2d6463ad9` |
| 15 | `web/control-room.css` | `53342f79d01bfc6c930584222073c70a13056e2da74a0683e153e2cdcb781f8f` |
| 15 | `web/delivery.css` | `2a0ff64be04279ae97a809e2bcea941a9588028d2c8122c4e086c78b19bf0e66` |
| 15 | `web/index.html` | `f695ac8ae60b9d98e8886bd2e4023344b178e49cc3f499e52230be4cdcabfbb5` |
| 15 | `web/local-audio.js` | `32377f6685d139bbcb319cf472ab92a318355fbe97cdb7a614737d20f5b7f5c5` |
| 15 | `web/media-viewer.js` | `326bb1a4ca831e94ad5a499e36fd09508b353e6f46462418bac1ed4b2e3f7ea7` |
| 15 | `web/mount-path.js` | `7271139fe424e01385a8612265280e16541d6d0698bf1ce338dd819300d812a0` |
| 15 | `web/operational-settings.js` | `17a4b3a937378890e6fdc0bae1c3814caedd9a3d2039016c479a9dfd217ce014` |
| 15 | `web/styles.css` | `c87856a2fa00d5c6457f1b5e0088ff8c08f78f1849a5be9515c569f7ea0a859c` |
| 16 | `.env.example` | `5675d2ba02b98a71229b0fb7d6de0a5e84db69d4667c4a5379405152c53838b3` |
| 16 | `AGENT_API.md` | `bb2c9eaccb1249bf1685e4de16457d92f2feb53ec7fa14571e5ec79705642e36` |
| 16 | `agent_api.py` | `75b42e78ab0e82bb99f5f81327575887d5caa32abd8c08bc7d4e56843c6fc52b` |
| 16 | `client_receipts.py` | `b6915c8c723633804085583a1ef1fcde14a9dbdca9ec6069f38cdea30185d29d` |
| 16 | `delivery_audit.py` | `f44b4fce33c73b6551b8f898138dfdd194ef8d222ee72a0ce5ad2448efa00c64` |
| 16 | `image.py` | `43a6956e73be9bde507a04cbbaf23f73c91f3423ef5a53f190ed7a1d09f623a3` |
| 16 | `import_v15.py` | `87dfdba3f570ffac984922e3affdb368cce3deb75db440577d0be2078320808d` |
| 16 | `local_audio_worker.py` | `2d185d86efd7e1646819c7b49a19218fc9e119295ecfda47588c07f98c003400` |
| 16 | `local_audio.py` | `72ff9a040c43d98e28cec6f393357ac77a7c64d012dd9a29e21b0397208bba7e` |
| 16 | `mcp_http.py` | `91d4bdece7b787343396e2cc0c7afa801effa037ebea8edd7d2b9cc2bd6cfedf` |
| 16 | `mount_path.py` | `54bb8741f2c936220acf2f5588f25e36a6d669590d0b47b42d7c4eea5fe3f243` |
| 16 | `operational_settings.py` | `cbc94f1c5f4a2f046b68b708e8871bf2be2b8756d0a6f87174d4addf1242519b` |
| 16 | `provider_json.py` | `ab37c6cf17f30253b3d342e2e69641b2cd047ec77c0e1f152e8c8ce1f9c86f18` |
| 16 | `README.md` | `c16ca93e9f73ea05166afea973e649ecb4a26c31ffc88aa1ec4444571a2fdf78` |
| 16 | `RELEASE-v16.12.md` | `f08000c0653629e58ca027f29273b9fa13b257f17dc28581a17fe6aeb7679404` |
| 16 | `RELEASE.json` | `370c5c8a6e18c04b7b677b08ec5dab256c8330e133e3ec3236d3643de313eb75` |
| 16 | `requirements.txt` | `3d24f0e798ee70632afa1e24c5e1a7a45d62eb8a2b3a3b8a15a3c96a9a64d1f5` |
| 16 | `start.sh` | `4ed4a0101993187a6bf1b7dbdd334c222fde33039308fff9412f1e472df6486a` |
| 16 | `UPGRADE-v16.10.md` | `6eaea6a9b433428efccaf0d5aa5ccf36695feeb245a00320e57cc941b1f7b320` |
| 16 | `skills/image-proxy-controller-v2.md` | `e717c54189ce74e6d7860e7af95312beff6010606fb88f3276a60552cd9b1d09` |
| 16 | `tank_v16/__init__.py` | `2e6302c0070c2ec24421f3961b88b96c85fd9d253a560b62e33ee9222154b469` |
| 16 | `tank_v16/agent_contracts.py` | `494d829141bdcaa831e4f7880ba6f9ed2e1996e00a6e8e98711aabedf23c98bf` |
| 16 | `tank_v16/app.py` | `8b346b29daa2da7bf5689227a7f6dd2ad0c12820eb1d6725a13a2f1e83f98711` |
| 16 | `tank_v16/audit.py` | `4dc672e1f5b0772414a7041d0f8787d1c833bfbb416f04f3e8f70839cf107d37` |
| 16 | `tank_v16/client_output.py` | `6a96515083dc8a688221d25ec96f978f76e2bd43ba0ee677405328f5925de064` |
| 16 | `tank_v16/database.py` | `6004115d9d79bee75f012eb4c91d6af6b365f2c914128549b1709cc1e918d9dc` |
| 16 | `tank_v16/entities.py` | `91b0114980c2436431b96ce9713ca0db8c9e815f0efe9812ae50acd4986ccc8c` |
| 16 | `tank_v16/internal_assistant.py` | `444df75934805ceb6cf6c48cea44db56f84dd5b09a3e4620d224d225bb27b242` |
| 16 | `tank_v16/media.py` | `caee806824a06a5c83ec226cfe9b154efcda6fd462280f48ffe469e42dad5e51` |
| 16 | `tank_v16/model_builder.py` | `88e98b1fb81eea5cc9709c0c3f0c15f605706c9ba072c6559dc2f9432afbfd5b` |
| 16 | `tank_v16/provider_profiles.py` | `8251dea02a8aa7f8e8023a168a63866df79c55157ec9028c1fa6d43b549ef102` |
| 16 | `tank_v16/provider_registry.py` | `1905327f8a82420d359d60e7b6862fa7be3832af544dd771d9b1921c10f7e7b2` |
| 16 | `tank_v16/request_controls.py` | `fb9023e76e3ad653c49a74c2689782cd642d687403989ccd9e75255de8f4a34f` |
| 16 | `tank_v16/request_ingest.py` | `c29b8265aaecb2105001b669e61a6a19928f9049613c3193feddb07b744a97b5` |
| 16 | `tank_v16/runtime.py` | `1d401c3b5dfc26ab1e587544ad9927912c32516b73ba7750e5aa2e9885f427e2` |
| 16 | `tank_v16/security.py` | `bf45ca1c21088074a74b9675a063a8f6d9c2335f8d27a1e7fd9ae668cd79fb06` |
| 16 | `tank_v16/settings.py` | `cca3a8797126c341182ae63960bc02bd120ecd85e5198131215066386bbcaf78` |
| 16 | `tank_v16/transports.py` | `242b5374ce33fca13304ca28e932e72e19477bc57c60853cad001f673cdd0c39` |
| 16 | `tank_v16/providers/__init__.py` | `a863bc0e5f8e1a188ff7026a696c1fd0d8d668f8f7e9186808aa04e007674797` |
| 16 | `tank_v16/providers/contracts.py` | `39444a4996dfa44bb7d46c36e457f3f20cedc7749db52c5ea84dc22c863f664b` |
| 16 | `tank_v16/providers/huggingface.py` | `8aa6bab8ea80b5527abbcecaddfa33fd87f9dadc974969a18a2da9682d3648e1` |
| 16 | `tank_v16/providers/README.md` | `270353a4ff1716a433ca148ffca36da64c1cbd31a8a05a0a84cfc55acbef1bde` |
| 16 | `tests/test_agent_router.py` | `76adc2c2518f80a683da845aff03266f29abe2faa64dbe35ac7ab4cd206d45f4` |
| 16 | `tests/test_control_audio_release.py` | `a0b23d4049e89762e34482dd8777b7bce43980f8748b517f373d7a063cd4d721` |
| 16 | `tests/test_delivery_media.py` | `b7d76b06f45838cfe695511acea1a6d8a50c638309b9119d2396f9f99b1f93da` |
| 16 | `tests/test_delivery_transport.py` | `de8bc8b3e8e94e609b0fa41b785970a35108f7c98f49dd9605c88242ade1acc8` |
| 16 | `tests/test_local_audio_receipts.py` | `9a34df19a498b0972a56b58edae8a2efe53d6403d387718fd20a81dba084c5df` |
| 16 | `tests/test_release_regressions.py` | `2ec7f359267908e9d02e9233c513e66a4b279c7ee28fa483370d114178411738` |
| 16 | `tests/test_v16.py` | `110a1f2f21451a00e3227d40e9b477db4d7de015d33e5c747b3bb9e7ce168359` |
| 16 | `web/app.js` | `5e310f82b185115e8e53da997918db576e7c22482f0139707ed32c9f46d7b58c` |
| 16 | `web/control-room.css` | `53342f79d01bfc6c930584222073c70a13056e2da74a0683e153e2cdcb781f8f` |
| 16 | `web/delivery.css` | `86d6fcf64ed37f1755b9a5ce2bcad46c77791bd64153d920e8c6220e44b5697c` |
| 16 | `web/index.html` | `25bc530f53dcce95b22d06c127d919ce214b8e29179c99a10f46fa616f27d276` |
| 16 | `web/local-audio.js` | `32377f6685d139bbcb319cf472ab92a318355fbe97cdb7a614737d20f5b7f5c5` |
| 16 | `web/manifest.webmanifest` | `9509232078f9db99c3266cd771073befaa3b682e84cea2d85f4ccc5d98fd492c` |
| 16 | `web/media-viewer.js` | `210387b15f4587c2bd66731766f4a08df6ff3565849f719b4df23179608955c6` |
| 16 | `web/model-settings.js` | `05c7b10f96d24784f3c0f52f6b712df4e04394a92457583b19213a73445b8076` |
| 16 | `web/mount-path.js` | `7271139fe424e01385a8612265280e16541d6d0698bf1ce338dd819300d812a0` |
| 16 | `web/operational-settings.js` | `17a4b3a937378890e6fdc0bae1c3814caedd9a3d2039016c479a9dfd217ce014` |
| 16 | `web/router-studio.js` | `659a5f0d8db45ff3759cc995fef1388feb793a689f12d46e04b58d9a5981d905` |
| 16 | `web/service-worker.js` | `6114d437e4040fb64fd673e55508475902b384c1c671103176e8e84566c75dd5` |
| 16 | `web/styles.css` | `e978109cdb460f03860c992b3de060c9bda8dc317ff8b576d4fcf3248e5eea0e` |

### 29.4 Generated and runtime files — deliberately not copied into this document

| Runtime class | Ownership, handling, and backup rule |
|---|---|
| v15 dashboard SQLite (`image.v15.dashboard.sqlite3`) | Legacy requests/catalog/learned-route data. Preserve alongside the control DB; do not confuse the two model tables. |
| v15 control SQLite (`tank.v15.control.sqlite3`) | Accounts, encrypted provider keys, sessions, models, settings, audit and artifacts. Preserve original IDs/keys during migration. |
| v15 `tank.v15.encryption.key` | Secret encryption material; never print or include in a public source archive. Back up securely with recovery procedures. |
| v16 data DB (`tank-v16-dev.sqlite3` in SQLite mode) | Filename is historical; do not interpret `dev` as permission to erase it. External SQL deployments use the configured database instead. |
| v16 `.v16_master.key` or externally supplied master key | Secret decryption/session material. Multiple nodes need deliberate compatible key management; copying only SQL is insufficient. |
| Environment/service configuration | May contain SQL credentials, bind/mount paths and secrets. Read selected nonsecret values only; do not dump into logs or RAG. |
| `runtime/retained` and configured media roots | Encrypted original artifacts and metadata. Owner-scoped access, reference counts and retention; never merge unrelated users by filename alone. |
| `runtime/local-audio` / data `local-audio` | Isolated Python environment, package marker, engine caches, models, job/temp files, private voices, install/worker logs. Installation state currently needs stronger validation. |
| `runtime/module-backups` | Recoverable managed-extension revisions. Keep change identifiers linked to audit events; do not silently delete during cleanup. |
| `.venv` and engine environments | Reproducible runtime dependencies, not release source. Pin manifests; exclude environments from final portable ZIPs. |
| `image.log`, install/worker logs, raw capture JSONL | Potentially sensitive diagnostics; sanitize ordinary access and use explicit retention. Raw credential capture is restricted and opt-in. |
| `__pycache__`, `.pytest_cache`, temporary outputs | Disposable caches only after confirming no active process needs them. Not application feature files or release payload. |
| Future embedding artifacts/manifests | Managed storage with hashes, model/runtime identity and active-job references. No default downloads on C: or into NextCloud. |
| Future vector/index storage | Adapter-owned persistence plus SQL active-generation manifests. Back up consistently with source/document metadata; never share local SQLite files across hosts. |

### 29.5 Baseline integrity and package observations

The 70 + 62 inventory matches the intended source/documentation set after excluding one `.pytest_cache/README.md` from each working root. The blueprint creation task did not modify these files. A separate final validation compares current fingerprints against this captured baseline.

The two release lines are not structurally identical: v15 includes the larger legacy image/provider execution modules and dashboard; v16 relies on a different generic transport/profile implementation. This explains some archive-size difference, but does not prove feature parity. The outstanding gaps and acceptance matrix, not compressed byte count, determine readiness.

## 30. Change control and unresolved decisions

### 30.1 Revision history

| Document revision | Date | Change |
|---|---|---|
| `blueprint-v1.0.0` | 2026-09-27 | Initial baseline/target blueprint and complete historical file inventory |
| `blueprint-v1.1.0` | 2026-09-27 | Agent onboarding, 600-second invitation exchange, 72-hour captures, service diagnostics and v17 beta implementation addendum |

### 30.2 Decisions made in this blueprint

- Local embeddings are the preferred default; existing registered providers can also supply embeddings.
- Initial vector adapters are Chroma for standalone use and Qdrant for shared service use; more can be added later.
- The initial compatibility-first local preset is MiniLM; BGE-small is an optional preset rather than a silent substitute.
- Uploaded GGUF uses a dedicated native runtime and must be validated as an embedding model.
- Existing administrator router keys grant agent management across accounts; regular users are limited to their own resources and explicit grants.
- Unified logs and visible category/subcategory navigation are cross-cutting requirements, not optional final polish.
- The initial v1.0.0 document was documentation-only. Section 31 records the subsequent authorized implementation; deployment and live verification are reported separately in the release handoff.

### 30.3 Must be resolved before implementation/deployment

1. Confirm the approved release scope and which phases should ship together; the blueprint is not blanket code consent.
2. Pin concrete versions and artifact revisions after testing on the actual target CPU/OS. Do not invent a known-good binary/version pair from this document.
3. Select the initial production vector service location and actual shared/object storage target. Defaults must not write to C: or a synchronized source directory.
4. Verify the installed OWUI version and preferred integration mode before configuring it.
5. Decide which external embedding routes are authorized for each private/shared collection and what cost/egress limits apply.
6. Verify the current remote services/ports and active jobs immediately before any live change.
7. Audit every admin-cross-account and user-owned endpoint before claiming the updated role model is complete.
8. Keep any offline recovery companion a separate approved item; it is not silently installed with ordinary MCP support.

### 30.4 Definition of done

The feature is complete only when the selected phase's UI, backend, API, agent tools, documentation, ownership checks, event evidence, and tests agree. A menu item, a model name, a 200 status, an installed package marker, or a ZIP file alone is not completion.





## 31. Agent access and v17 beta implementation addendum

### 31.1 Authority and release boundary

The owner requested a second agent-facing Markdown file, temporary connections, read-only personal diagnostics, provider-payload authoring, attack/payload capture, service-level logs and a v17 beta combining the current UI style with v16 model routing. The follow-up “i bought more credit finish this” authorizes implementation and deployment of that work. It does not remove permission, backup, test, privacy or paid-inference constraints.

The implementation release tags are v15.33-agent-access and v17.00-beta.1. The 132-file inventory above is the unchanged HISTORICAL v15.32/v16.12 baseline, not a claim that newly added files existed in that baseline. The final release manifests identify every shipped new/current file.

v15 is the compatibility update, retaining its existing provider engine and databases. v17 beta derives from the v16 router, preserves its model/profile/provider workspace and adopts the same compact control-room design used by v15. It is not a claim that every legacy provider behavior has been ported or every future blueprint feature has shipped. It must run beside v15 with a separate database.

### 31.2 Connection guide and temporary access

The second source document is 4My-Agent-Connection-Guide-v1.0.0.md. Each release packages it as docs/agent.md and serves a base-path-aware rendered copy at /agent.md. Its public copy contains no credentials.

The signed-in /agents screen exposes invitation creation, redacted captures, source discovery, system/service log readers, internal AI diagnostics and blueprint retrieval. A password check is required before generating an invitation. Normal users cannot mint administrator authority. Permanent router API keys continue to work and no additional permanent agent key is mandatory.

The invitation URL contains an opaque random locator. It is sensitive despite not being the user's permanent API key. Its Markdown contains a one-use exchange code. The link is invalidated on successful exchange, rather than initial GET, to avoid accidental consumption by previews. Exchange is transactionally single-use. Temporary bearer access ends at the original expiry, 300 or 600 seconds after creation; no refresh token is issued and exchange does not restart the clock.

“Self destruct” means revoking server-side authority and expiring/removing retained invitation data. It cannot erase a previously downloaded document, browser cache outside the service, or a chat transcript. Responses prohibit caching and indexing; the application access-log filter masks the invitation path. External gateways must also be configured not to retain secret URLs.

Read-only access does not mean public access. Personal logs require the owner's key/session or a scoped invitation. Administrator invitations can read all accounts/system sources; a regular user's invitation is limited to their own account. All management operations recheck current identity and role. Regular users cannot alter system modules.

The current invitation exchange is a 4My protocol, not an OAuth enrollment implementation. Header-capable MCP/HTTP clients can use it; OAuth-only integrations require a compatible authorization integration. Markdown alone does not automatically register a server in every client.

### 31.3 Actual new endpoints

| Endpoint | Access and purpose |
|---|---|
| GET /agent.md | Public sanitized connection instructions |
| GET /agents | Signed-in diagnostic and invitation UI |
| GET /api/agent-control/capabilities | Public capability description |
| GET /api/agent-control/identity | Authenticated effective account/access/expiry |
| GET/POST /api/agent-control/invitations | List authorized invitations / browser-session plus password creation |
| DELETE /api/agent-control/invitations/{id} | Owner or administrator revocation |
| GET /agent-invite/{opaque}/agent.md | Secret, expiring invitation document |
| POST /api/agent-control/redeem | Atomic one-use exchange |
| GET /api/agent-control/logs | Scope-filtered capture/agent events |
| GET /api/agent-control/logs/sources | Authorized existing and new diagnostic sources |
| GET /api/agent-control/logs/system | Administrator bounded journal/kernel/application/audio evidence |
| GET/PUT /api/agent-control/settings | Administrator capture/source settings |
| GET /api/agent-control/docs | Administrator exact blueprint sections/search, document hash |
| POST /api/agent-control/assistant | Administrator diagnosis using the configured helper |
| GET /v1/audio/models | Public local-audio model discovery with /api and /api/v1 aliases |

Existing /mcp and /api/agent endpoints remain. New operation names are agent.identity, agent.logs, agent.system, agent.sources and agent.docs. Existing request logs and retained media remain available from their established operations. Source discovery connects them; the beta does not destructively merge historical databases or duplicate every service log in SQL.

### 31.4 Payload authoring, capture and logging

The existing skill_params.provider_params envelope continues to supply per-model request parameters. v17's 4my-route/1 declarative workspace supports schema-derived request mappings, asynchronous polling and response normalization. Credentials are referenced separately. New draft activation is add-only; revising an existing model is a separate action with revisions/rollback. No arbitrary generated program is accepted as a declarative route.

The REST facade now carries explicit target_user_id for administrator cross-account work and confirm_paid for chargeable tests. The original actor/target is audited. The server must not interpret a tool's mere availability as permission to spend money. Four tests per draft remains the existing upper bound; agents must not evade an overall user budget by making more drafts.

The new capture layer is a streaming ASGI tee. It observes consumed inbound bytes and outgoing response messages without pre-reading or replaying them. Normal defaults: enabled, response capture enabled, three-day retention, 256 KiB maximum retained body bytes per direction. Truncation is marked. Existing provider slug paths are excluded from duplicate capture. Unknown/non-provider paths retain their actual status codes and are not automatically forwarded.

Capture redacts secret fields and token patterns, omits sensitive onboarding/reveal paths, replaces binary/base64 data with metadata where recognized, and records response send completion separately from client acknowledgement. Application logging failures must not invalidate the original response.

All diagnostic sources are discoverable to agents through a common management surface. The system reader supports configured systemd service units, kernel records and existing application/audio files. It is bounded, administrator-only and read-only; it does not expose arbitrary command execution or arbitrary filesystem paths. Missing sources are reported as unavailable rather than silently treated as healthy. Reverse-proxy logs can be included by selecting its actual service unit; file-only logs need an explicitly implemented reader.

The internal chat can use redacted captures and selected service evidence. It currently diagnoses and proposes repairs; it does not autonomously apply its own code edits. Approved external agents use explicit existing management operations for changes. This limitation is deliberate and must remain visible.

### 31.5 First-run SQLite/MySQL in v17

The first-run form asks for administrator username/password and SQLite or MySQL/MariaDB. MySQL fields include hostname, port, database, username and password. The database and SQL login must already exist; the router creates its own tables using that account's table privileges. It refuses a populated router database during fresh beta setup to avoid attaching to production accidentally.

The connection is stored in an encrypted, access-restricted database-connection.json under the instance data directory; the encryption key stays outside the database. The locator is loaded before initializing the application on restart. UI configuration avoids manually editing source/env files. Existing configured installations keep their data.

No bootstrap authentication token is introduced. Restrict exposure until the owner creates the first account. The setup flow is serialized inside the single beta process. Shared/multi-writer initialization, in-place SQLite-to-MySQL migration, and full HA require their separate acceptance gates; do not claim these from a dropdown or successful table creation alone.

### 31.6 Files added/changed after the historical inventory

| File | Responsibility |
|---|---|
| agent_control.py, both releases | Invitation persistence/exchange, scoped authentication, redaction, capture tee, settings, log sources, guide/docs routes, helper diagnostic endpoint |
| agent_api.py, both | Enforced operation scope, paid-test assertion, administrator target-user relay; existing UI/session policy reused |
| mcp_http.py, both | Propagates paid-test and target-user fields to the same management layer |
| web/agent-console.html, both | Visible connection, captures, service logs, helper and documentation tabs |
| docs/agent.md, both | Public-safe agent instructions rendered with the actual base URL/version |
| docs/blueprint.md, both | Exact-section architectural source; admin retrieval without mandatory RAG |
| tests/test_agent_access.py, both | Invitation replay/expiry, read-only enforcement, ownership, redaction and stream preservation |
| control_plane/app.py, v15 | Integrates with existing account/session/credential storage; additive tables in the existing control DB |
| requirements.txt, v15 | SQLAlchemy required for portable additive agent tables |
| tank_v16/app.py, v17 | Integrates agent control, admin-key management policy and database setup; legacy API namespace retained for compatibility |
| first_run.py, v17 | Encrypted database locator, SQLite/MySQL selection and safe fresh table initialization |
| web/index.html / web/app.js | New visible entry point; v17 setup controls; release tags |
| version constants and release manifests | UI/API/package revision consistency |

The inherited tank_v16 package/API namespace in v17 is a compatibility implementation detail. Public application/release tags must say v17.00-beta.1. Do not rename stable URLs merely to match the marketing version.

### 31.7 Deployment and tests

The currently observed Trixie v15 runs on 7555. v16 remains on 8766; older 8765 is left alone. Port 8767 was observed unused and is the v17 beta target. Recheck immediately before binding. v17 has its own code directory, data directory, service unit and database; do not mount v15 data into it as writable state.

Before v15 restart: check active jobs, back up code and live SQLite databases with consistent snapshots, preserve encryption keys/media/runtime data, announce the interruption, and prepare rollback. Copy only release-manifest files. Never copy test databases, keys, model caches or virtual environments from the development directory.

Automated verification must include the full inherited suites, new access-control tests, fresh SQLite setup/restart, failed MySQL setup without data loss, compatible MySQL DDL/connection behavior, prefixed URLs, keyless discovery, streaming preservation, exact source retrieval and login protection. A live MySQL transaction test requires a test server and credentials; report separately if unavailable. Do not substitute a schema compilation test for live database proof.

### 31.8 Work that remains target architecture

The extensive local/provider embedding broker, HF/GGUF embedding installer, Chroma/Qdrant RAG lifecycle, automatic cross-node migration, fully unified physical event store, independent offline recovery daemon and unrestricted autonomous self-repair are not made real by this addendum. Their detailed designs and acceptance gates remain above. Exact blueprint retrieval and authenticated remote management are usable without them.

End of blueprint blueprint-v1.1.0.



## Current 15.6.3-r5.5 agent link behavior

The previous 600-second temporary invitation design is superseded. New links never expire automatically, create a normal account-owned read/full Tank key, and provide that key through a separate one-time JSON download. The key is tracked in normal API key management and audit events and is revoked from either API key management or Agent access. The Markdown contains the endpoint and the one-time credential-file URL, not the API key.

## Permanent maintenance, source repair and screenshots
Retrieve maintenance.history and maintenance.source before changing anything. Internal chat and MCP share the control database. The runtime guide is docs/maintenance-guide.md and can be read by the authenticated maintenance.source operation. Every mutation requires change_note reason, evidence, validation and rollback; source changes are staged, syntax checked, snapshotted and health checked with automatic restore.
