# 17.0.0-beta.3

This revision refreshes installed Whisper models on startup, identifies the signed updater on HTTPS mirrors, and keeps managed dependencies available across updates.

# 17.0.0-beta.2


LocalAI runs on private loopback. Start a separate service on 8767. Local inference → LocalAI manages the runtime and gallery. Key access is explicit. Edge retains its Microsoft adapter. Cloud providers remain direct. No production database is included. Test on a separate host before migration.

In Models select multiple upstream cards, choose Combine selected, give the client one name, and add, reorder or remove routes by endpoint. Choose the input trigger for each. First match wins unless an explicit routing rule or the optional AI selector chooses within that group. No automatic second paid generation. Use Refresh list or Look up model for live metadata. Save verifies discovery. Use Playground separately for inference. Assign the new alias in Workspace → API keys → Model access.

Ask the router queues a background session. Use Workspace → Repair sessions after navigating away. If the gateway drops the connection, check that session before resubmitting.

For new Tank-key images use GET /api/v1/results/{tank_result_id}?index=0 or /v1/results/{tank_result_id}. Send the SAME Tank key. The zero-based index selects a specific output. Optional format values are image, metadata, url (key still required), and b64_json. The primary normalized image is encrypted on disk for ten minutes by default, or 30 days when retained. Provider originals and temporary signed links are separate. Uncached third-party passthrough URLs and old logs do not automatically gain this index. MCP view_image returns actual pixels up to 32 MiB. A vision-capable client must consume the tool result. No inspection or retry should be claimed on missing pixels.

Workspace → Tools supports restricted Python expressions over text. This is not unrestricted Python execution on the host. A named expression may send text to one allowed /v1 chat model with explicit inference confirmation. The error template returns log evidence for the calling LLM to explain. The image verification template returns bytes for comparison by a vision model. Do not regenerate to inspect.

Admin → Check updates and the updates.check agent operation compare signed inventories. Activation stays with the Linux operator. See the installer guide.

# Release 17.0.0-beta.2

In Models select multiple upstream cards, choose Combine selected, give the client one name, and add, reorder or remove routes by endpoint. Choose the input trigger for each. First match wins unless an explicit routing rule or the optional AI selector chooses within that group. No automatic second paid generation. Use Refresh list or Look up model for live metadata. Save verifies discovery. Use Playground separately for inference. Assign the new alias in Workspace → API keys → Model access.

Ask the router queues a background session. Use Workspace → Repair sessions after navigating away. If the gateway drops the connection, check that session before resubmitting.

For new Tank-key images use GET /api/v1/results/{tank_result_id}?index=0 or /v1/results/{tank_result_id}. Send the SAME Tank key. The zero-based index selects a specific output. Optional format values are image, metadata, url (key still required), and b64_json. The primary normalized image is encrypted on disk for ten minutes by default, or 30 days when retained. Provider originals and temporary signed links are separate. Uncached third-party passthrough URLs and old logs do not automatically gain this index. MCP view_image returns actual pixels up to 32 MiB. A vision-capable client must consume the tool result. No inspection or retry should be claimed on missing pixels.

Workspace → Tools supports restricted Python expressions over text. This is not unrestricted Python execution on the host. A named expression may send text to one allowed /v1 chat model with explicit inference confirmation. The error template returns log evidence for the calling LLM to explain. The image verification template returns bytes for comparison by a vision model. Do not regenerate to inspect.

Admin → Check updates and the updates.check agent operation compare signed inventories. Activation stays with the Linux operator. See the installer guide.

# 17.0.0-beta.2

- Added per-account model groups, explicit model access, owner-based expiry defaults and numeric lifetimes for API and agent keys. Existing clients keep their current catalog through an upgrade snapshot. The key list shows group memberships and individual grants.

# 15.6.3-r5.20.19

- Route generation requests with image inputs through the selected editing endpoint according to each combined model's policy.
- Add a dedicated image preset editor with five editable starters, sample preview, and AI-assisted form filling.
- Expose resize, output quality and EXIF controls while keeping existing output settings and bindings.

# 15.6.3-r5.20.18

- Compose one client model across providers and endpoints. Look up exact Replicate models when absent from catalog pages.
- Keep Chat Completions and Responses delivery consistent with the connected client, including buffered SSE for an upstream JSON result.
- Add PostgreSQL vector storage with a pinned embedding model, exact embedding reuse, and owner-scoped document search.

# 15.6.3-r5.20.17

- Save one text model with native Chat Completions and Responses, selected by request URI.
- Add directly from Models, separate cloud setup into responsive tabs, and check provider metadata at Save.
- Show advertised capabilities and vision evidence, persist MiniLM across revisions, and link completed local voice previews from logs.

# 15.6.3-r5.20.16

- Add selectable image processing presets, optional HTTP upscalers, EXIF camera profiles, sample previews, and per-model assignments.
- Add settings validation and readback, saved AI repair sessions, and bounded native schema repair that remembers verified fields.
- Add ordered prompt rules for named Tank models. Hide image-only controls for text models.
- Fix duplicated hosts in absolute cloud image URLs so follow-up readers can retrieve the returned bytes.

# 15.6.3-r5.20.15

- Recover WaveSpeed edit schemas from the public schema or authenticated model catalog with faster recovery after failed lookups. Check for a verified edit sibling, reuse exact-model fields learned from valid submissions, and allow explicit schema refresh. Unknown mappings still stop before submission.
- Add Fix it in log details and Workspace repair sessions. Browser and MCP share asynchronous saved session progress, tool calls, Chat Completions and Responses support, and the existing staged source repair and rollback. Opt-in diagnostic inputs can include returned images, a retained video frame, or a transcript from the local Whisper service.
- Keep Replicate terminal failures distinct from polling failures. Recheck the same accepted prediction up to six consecutive transient lookup failures. Provider moderation remains terminal.
- Improve audio capability diagnostics and let Whisper choose an automatic supported precision after switching to CUDA. Report incompatible explicit precision selections. Pocket TTS reports its actual PyTorch CUDA availability and Moonshine remains CPU-only.

# 15.6.3-r5.20.14

- Run console speech previews in server-side background jobs. The submit returns immediately; the console follows the job and retrieves the audio when ready.
- Store the preview encrypted and accessible only to the job's account for up to an hour. Concurrency and output size are bounded. The OpenAI speech API retains its existing synchronous and streaming response behavior.
- Includes the inline log and media preview release, live task navigation, and the Moonshine clone reference transcription fix.

# 15.6.3-r5.20.13

- Expand request summaries and AI review in the log row. Fetch summary metadata on expansion, full JSON on demand, and media only when opening its preview or lightbox. The preview includes a direct original download.
- Convert Moonshine voice references without saved transcripts with local speech recognition before initializing the clone. Report queue, transcription, loading, synthesis and encoding phases.
- Show speech, transcription and Playground requests immediately in Tasks. A task can reopen its original screen or jump to the request log when the server assigns an ID.
- Scope console audio trace visibility to the authenticated owner and correlate worker stages with the originating task. Return one request ID header from Playground.

# 15.6.3-r5.20.12

- Replace the upstream picker with a responsive capability checklist. One public ID can have separate generation and edit bindings. WaveSpeed siblings resolve to the appropriate upstream IDs, and existing routes keep their settings on repeat import.
- Use the provider's published image field where available, with an editable field and schema lookup for edits. Import selected capabilities in a single database transaction.
- Open related settings from endpoint details. Switch a saved model's generation and edit operations directly in Playground. Switching to generation clears a previously attached edit source.
- Load compact text rows for logs and live progress. Open a selected request for payloads, media previews, originals, download and AI review. The list transfers no media.
- Add a per-key 10-minute chart and expose the same buckets in existing API/MCP usage results.
- Add saved-route configuration checks to the console and MCP, and verify the console status and model catalog before reporting a source repair as healthy.

# 15.6.3-r5.20.11

- Serve the dashboard from compact telemetry instead of decoding retained inference records on the request path. Expensive refreshes run in the background. Model lists can use the current catalog during discovery.
- Cache eligible deterministic, non-streaming cloud text responses in a bounded encrypted SQLite cache. The existing encrypted media store remains separate.
- Send generation requests carrying source images to compatible edit routes. For owned models, enable validated image input repair to reuse exact image-field and dimension constraints in SQLite. The schema must support the chosen field for it to be learned.
- Add optional ordered model fallback for confirmed technical preflight errors and a configurable native image response deadline. If a tracked request outlives the deadline, the 504 response includes its request ID for checking Logs before retrying.
- Optional Tank prompt enhancement and source vision are separate settings. Provider policy refusals should be surfaced without rewriting the request to defeat provider enforcement.
- Show API key usage totals, including reported tokens, and let owners remove inactive keys from their key list while retaining audit history.
- Organize Cloud Routing around provider model discovery and saved route profiles, keep navigation icons available when the sidebar is collapsed, and provide a floating contextual Router AI button for administrators.

# 15.6.3-r5.20.1

- Fixed misleading audio availability: disabled audio remains visible, with a prominent enable switch and per-engine installed state; saved TTS/STT defaults are selected for previews.
- Applied the audio enabled flag consistently to bundled workers and direct Edge/Whisper routes. Disabled requests return HTTP 503, with the original local status preserved through the shared OpenAI error wrapper.
- Installation tasks include their actual install-log tail and return to Local inference from the task indicator.
- Persisted audio voice files and worker/install logs under the router data directory instead of versioned source directories, with a first-use migration of existing voice/log data.
- Fixed the oversized LocalAI startup checkbox; it now uses a compact inline checkbox with its label. Startup state is read from systemd rather than a stale configuration flag.
- Verified all five engines through Tank: Edge, Moonshine and Pocket TTS produce WAV files; Faster Whisper and Moonshine STT transcribe the same sentence correctly.
- Included the previously staged version-independent mandatory image-review skill. Open WebUI generation/edit integration remains unverified because the target client was not identified; API vision tests are not presented as client verification.
- Only Trixie Tank service on port 8766 was updated. Existing cloud discovery/model routing and the managed LocalAI runtime are retained.

# 15.6.3-r5.20.1

- Added authenticated per-account OpenAI-compatible model discovery using the saved API base URL and encrypted credential, without requiring a provider module.
- Added Select models to Provider accounts: searchable upstream model list, multiple selection, editable public names, capability choices and assignment to the selected account/user.
- Fixed streaming model-alias rewriting: httpx Response.content is read-only; Tank now builds the client response from the rewritten SSE body.
- Verified against a real Venice upstream configured through the generic cloud connection. Both /v1 and /api/v1 list and call renamed models for administrator and non-admin Tank keys.
- Verified unassigned-user model hiding and inference denial, Responses-to-Chat conversion, and streamed chat response delivery. No image generation was submitted during these checks.
- The first Hugging Face check returned provider HTTP 402 for exhausted credits; this was preserved as an upstream error rather than claimed successful.
- Saved administrator profile tank-cloud-chat uses the generic OpenAI-compatible account. Temporary verification keys were revoked and verification users disabled.
- Deployment remains Trixie port 8766 only; LocalAI and audio changes from r5.17 remain in place.

# 15.6.3-r5.20.1

- Restored AudioGateway.models(), accidentally removed in r5.16; fixes the audio catalog HTTP 500 and restores Edge TTS/Whisper discovery.
- Added administrator LocalAI runtime install, uninstall (retains models), start/stop and boot controls. Runs with its web UI disabled on loopback, with a generated internal credential.
- Added server background jobs and task-bar progress/log polling, explicit gallery-model installation, installed-model selection and registration in Tank model profiles.
- Added a managed-process dialog with administrator stop controls; existing audio services use their existing controls.
- Kept public Tank service on port 8766, existing database and credentials. LocalAI uses an available internal port.
- LocalAI 4.12.1 is downloaded on install; the clean ZIP contains all Tank code and installer, excludes runtime binaries/models and secrets.
- No local inference model is downloaded automatically. Existing speech engines remain separate until explicitly replaced by a compatible LocalAI model.

## 15.6.3-r5.20.1
- Added selected local audio and MiniLM routes to per-user model routers.
- Added a dedicated Local inference section and username-scoped `/api/<username>/v1` endpoints for selected models and voices.

## 15.6.3-r5.15-models-ui
- Restored direct UI access to local audio, embeddings, and cloud routing.

## 15.6.3-r5.15-models-ui

- Fixed global `/v1/models` catalog merging that raised `NameError` and returned HTTP 500.
- Catalog entries for one model now merge supported capabilities into a single model record.
- The existing authenticated `/mcp` Streamable HTTP endpoint remains the MCP path; module lifecycle and per-user module grants are not implemented in this release.
- Verification: focused regression test passed; deployment health and model catalog endpoints are checked after cutover.

## 15.6.3-r5.13-image-readback-audio (2026-11-08)

- AI review can inspect unexpired encrypted return images for the authorized request even when long-term media retention is disabled.
- Return image URLs are stored under the persistent data directory across versioned upgrades; new names use 128-bit random suffixes.
- Public Edge TTS voice discovery no longer fails when a client omits or sends an unrelated credential; inference remains authenticated.
- Fresh installs keep the app, Python environment, and entry point together in the versioned application directory.
- No paid provider generation was run; see RELEASE-15.6.3-r5.13-image-readback-audio.md for verification limits.
## 15.6.3-r5.12-cloudproxy-routing (2026-11-08)

- Added persistent account and image rate limits with administrator defaults and saved per-model/router controls.
- Added isolated cloud model discovery/routing and per-model stream and AI interception controls.
- Fixed old-database rate-limit migration ordering; clarified STT/TTS labels and persistent task progress controls.
- Added versioned Linux installation and PowerShell-over-SSH deployment helpers.

## 15.6.3-r5.11-log-export-layout (2026-11-06)

- Fixed log-card overflow and removed the nested log scroll area.
- Added media downloads and full stored request-trace JSON export beside AI review.

## 15.6.3-r5.9-log-center (2026-11-05)

- Fixed anonymous Open WebUI voice-catalog requests on provider-slug routes. Invalid supplied credentials remain rejected; synthesis remains authenticated.
- Updated the dashboard and page title to show the active build tag.

## 15.6.3-r5.9-log-center (2026-11-05)

- Fixed 4K megapixel budget parsing through the shared size-tier parser.
- Added per-user named model-router aliases bound to saved chat, vision, embeddings, image, and audio profiles, with optional internal-AI selection among that user's routes.
- Added generic OpenAI-compatible cloud endpoint URLs; existing Abliteration account credentials and profiles are migrated to this generic account type.
- Prompt extraction defaults to aspect ratio only and is editable from Settings alongside system-wide prompt rewrite guidance.
- Added AI-assisted draft suggestions for prompt settings; suggestions are review-only until saved.

## 15.6.3-r5.7-abliteration-provider (2026-11-05)

- Added Abliteration.ai OpenAI-compatible Chat Completions and Responses.
- Added per-key model discovery and direct Anthropic Messages route passthrough.

## 15.6.3-r5.6-imagerouter-provider (2026-11-05)

- Added ImageRouter.io as an OpenAI-compatible chat, Responses, image, and video provider.
- Added provider-scoped `/v3/models` discovery and modality-aware model capabilities.

## 15.6.3-r5.5-agent-key-links

Permanent scoped agent setup links with a one-time credential file; removed invitation timeout. Keys are manageable and revocable with normal account API keys.

# 4My Model Router — Change Log

## 15.6.3-r4-model-router-foundation (2026-11-01)

- Added a top-level Models & routing page with one catalog for account-visible cloud routes, local audio engines, and embeddings.
- Moved local audio controls out of the collapsed endpoint guide.
- Added profile-level vision fallback, message-history compaction, and deterministic text caching controls.
- Added Chat Completions, Responses, and legacy Completions request/response translation across saved text profiles, including SSE wrapping for non-streaming upstreams.
- Kept 15.55.2 on port 7555 and its data untouched; this revision targets 15.6.3 on port 8766.

## 15.6.3-r3-retained-media-path (2026-10-30)

- Fix retained log images disappearing after a code-tree replacement. Encrypted
  media now lives beside the control database under the persistent data directory.
- Copy legacy encrypted media into persistent storage on startup without deleting
  the original files.
- Restore the four retained images displaced by the r2 code-tree replacement.
- Show the complete revision tag, 15.6.3-r3, in the main UI header.

## 15.6.3-r2-mobile-media-assist (2026-10-28)

- Tightened phone layout for the account selector and log cards; log controls
  jump to the first or last visible request without nested scrolling.
- Added owner-scoped AI review on any request row. When retained output images
  exist, on-demand review can send up to two images (8 MB total) to the configured
  vision-capable internal model with the sanitized request trace.
- Read-only and full MCP/API keys can read retained media for their own account;
  cross-account access still requires an administrator to select that account.
- Added administrator routing controls for local or remote OpenAI-compatible
  Edge TTS and Whisper endpoints. Credentials stay encrypted in router storage.
- Added a reviewed-only AI mapper for pasted provider JSON to suggest profile
  model, endpoint, query-control, image-key, and provider-parameter fields.
- Model profiles remain account-scoped; disabled profiles are omitted from that
  account's served model catalog, and profiles can be deleted in Workspace.
- Visible build tag: 15.6.3-r2-mobile-media-assist.

## 15.6.3

- Unspecified image edits now send the first source image's aspect ratio only;
  provider-selected size remains native and no synthetic dimensions are added.
- Encrypted return media is read from disk on every fetch; raw image bytes are
  no longer retained in the per-worker in-memory cache. A fetch does not consume
  the item, so repeat reads remain available through the configured TTL.
- Added administrator-only encrypted-cache size/status and an explicit,
  confirmation-gated clear action on the status page.
- Logs now use a single document scroll with sticky controls on mobile and
  server-side search across retained request records.
- Administrators can ask the configured internal AI to analyze a failed or
  incomplete request directly from its log row; the answer is displayed with
  the request ID and audited. It is diagnostic-only and does not change code,
  settings, or resubmit a potentially billable provider call.
- Added request-search and source-aspect regression coverage.

## 15.6.1

- Disable the broad post-completion edit-to-generation guard by default. It was
  keyed by provider, provider credential, and model family, so it could reject
  unrelated later generations even after a failed edit.
- Keep the short-lived in-flight guard for genuinely concurrent ambiguous
  edit/generation requests. The completed-request guard remains opt-in through
  `TANK_EDIT_GENERATION_GUARD_SECONDS`.
- Add a regression test for the reported WaveSpeed Seedream edit-then-generation
  case and retain explicit tests for opt-in and in-flight protection.

## 15.6

- Simplified product and UI version label to `15.6`.
- Added the blue-gray theme alongside light and dark themes.
- Reworked Logs to keep the toolbar visible while the log list is the only
  scrollable area. Added search and top/bottom controls.
- Moved log-access and media-retention controls to Workspace settings.
- Added per-file downloads and image, audio, and video previews in retained
  request logs. Audio/video previews attempt hover playback on desktop and
  retain native controls for touch devices.
- Added authenticated delivery MIME types for common retained audio and video
  formats.
- Added agent guidance describing the current MCP mutation boundary and the
  required staged-release, test, audit, and rollback procedure for core fixes.

## Release notes

See `RELEASE-v15.6.md` for scope and verification status.
# 15.6.3-r1 — Unified workspace (2026-10-28)

- Added named router API keys with read/full access, optional expiry, up to ten keys per account, and individual revocation without invalidating sibling keys.
- Added an integrated top-bar assistant dialog, moved internal LLM setup under Workspace, and placed local audio engines under Endpoints.
- Removed the agent iframe from the application shell and hid raw module editing and local-service internals from normal administration navigation.
- Local Whisper now binds to loopback. Managed secondary services choose another available port when the configured port is occupied.
- Removed the service unit's hard-coded `/tank` mount prefix so the app can follow the reverse proxy's externally supplied URI prefix.


# 15.6.3-r5 — Visible local model installation (2026-11-01)

- Added visible, administrator-triggered installation and status for local MiniLM embeddings on Models.
- Moved Moonshine and Pocket TTS installation controls to the top of the Models audio section.

# 15.6.3-r5.1 — Remove cross-request generation fallback block (2026-11-01)

- Removed the active/recent edit-to-generation guard that rejected a separate generation while an edit was still running.
- Kept edit-to-edit duplicate handling; no completed edit result can be substituted for a generation.
\n# 15.6.3-r5.2 — Faster large-image response preparation (2026-11-01)\n\n- High-resolution WebP responses use encoder method 0 at unchanged image quality; added conversion and encrypted-persistence timing logs.\n
## 15.6.3-r5.12-cloudproxy-routing (2026-11-08)

- Added persistent account and image rate limits with administrator defaults and saved per-model/router controls.
- Added isolated cloud model discovery/routing and per-model stream and AI interception controls.
- Fixed old-database rate-limit migration ordering; clarified STT/TTS labels and persistent task progress controls.
- Added versioned Linux installation and PowerShell-over-SSH deployment helpers.

## 15.6.3-r5.12-cloudproxy-routing (2026-11-08)

- Added persistent account and image rate limits with administrator defaults and saved per-model/router controls.
- Added isolated cloud model discovery/routing and per-model stream and AI interception controls.
- Fixed old-database rate-limit migration ordering; clarified STT/TTS labels and persistent task progress controls.
- Added versioned Linux installation and PowerShell-over-SSH deployment helpers.

## 15.6.3-r5.12-cloudproxy-routing (2026-11-08)

- Added persistent account and image rate limits with administrator defaults and saved per-model/router controls.
- Added isolated cloud model discovery/routing and per-model stream and AI interception controls.
- Fixed old-database rate-limit migration ordering; clarified STT/TTS labels and persistent task progress controls.
- Added versioned Linux installation and PowerShell-over-SSH deployment helpers.


