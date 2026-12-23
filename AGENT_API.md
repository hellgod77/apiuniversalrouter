# Agent access — 4My Model Router 15.6.1

Both builds expose `GET /api/agent` and `POST /api/agent/{operation}`.
Authenticate with `Authorization: Bearer <Tank router key>`.
The manifest lists operations and the existing application endpoint each uses.
Calls accept `body`, `query`, and `path` JSON objects. They enforce the same
account ownership and administrator permissions as the web interface.

The agent API controls configuration. `/v1/...` remains the inference API and
can serve clients or a locally configured helper LLM. A provider passthrough
call goes to `/{provider}/v1/...` with that provider's key. Native arbitrary
provider URIs are also available in v16. These are separate credentials.

## Safe repair and rollback rules

The internal assistant and MCP must distinguish a diagnosis from a change.
They may make supported, audited changes only through the authenticated
management operations exposed by this running release. Provider extension
writes are confined to `providers/custom` or `extensions`, are syntax/JSON
validated, and preserve the previous file in `runtime/module-backups` before
replacement. A managed change should be tested in the Playground before it is
treated as fixed. If it fails, restore the saved prior file and reload modules.

Do not edit `image.py`, `tank_modules`, the database, credentials, service
units, or the active release in-place through an LLM-generated command. The
current MCP has no core-release activation or service-manager operation. A
core repair must be staged as a separate release directory, recorded in
`CHANGELOG.md`, compiled and tested before activation, and switched only with a
known-good rollback target. Never claim a repair succeeded until health and a
targeted regression check pass. Never repeat a provider request just because
the response transfer was interrupted; it may already have been billed.

## Per-request parameters, both releases

```json
{
  "model": "YOUR_SAVED_ROUTER_MODEL",
  "prompt": "Your full prompt",
  "images": ["https://example.com/source.png"],
  "skill_params": {
    "provider_params": {
      "resolution": "2k",
      "enable_prompt_expansion": false
    }
  }
}
```

An agent can POST that object normally to `/v1/images/edits`, or wrap it as
`{"body": {...}}` and POST to `/api/agent/images.edit`. The request-specific
parameters do not edit a saved model. The provider still validates which
parameters that particular model supports.

The URL equivalent, particularly for v15 clients, is:

```text
?imgkey=images&params=%7B%22resolution%22%3A%222k%22%2C%22enable_prompt_expansion%22%3Afalse%7D
```

`imgkey=images` names the default source-image field. It does not select a
provider. On v15 a raw provider model works at `/wavespeed/v1/images/edits`.
The global `/v1/images/edits` also accepts `wavespeed:provider-model-id`, or
`X-Tank-Provider: wavespeed` with a raw model. It no longer requires prior
catalog discovery. A model that could belong to multiple providers still
needs an explicit selection.

## v15 provider files and live model bindings

- `providers.list` / `providers.save`: administrator-managed provider registry.
- `accounts.list` / `accounts.save`: encrypted accounts. Save body fields are
  `provider_id`, `label`, `secret` (and optionally `id` to update).
- `models.list` / `models.save`: body fields `provider_account_id`, `public_id`,
  `provider_model`, `capability` (e.g. `images.edit`), `image_key` (default
  `images`), `provider_params`, and optionally `id` to update. Saved bindings
  are immediately visible to that account's router key.
- `modules.write`: administrator body `area: "providers"`, a relative `.py`
  `path`, and `content`. The existing module manager validates Python syntax
  and backs up the prior file. Then call `modules.reload` to activate it.
- `logs.list`: the account's logs, including retained-image links when enabled.

## v16 declarative provider and model files

- `providers.save` upserts by `slug`; body also includes `display_name`,
  `base_url`, `native_path_prefix`, `transport: "http"`, and `definition`.
  Optional `definition.recipes[capability]` contains `target_url`, `mapping`,
  `polling`, `output`, and `execution_mode`. `{model}` in its target URL is
  substituted when creating a route. Existing saved models retain their own
  mapping until explicitly updated.
- `accounts.save` uses `provider_slug`, `label`, and `provider_key`.
- `models.inspect` accepts `provider_slug`, `model`, and a JSON `schema` or
  supported `sample_code`, returning a route recipe. Optional
  `provider_account_id` associates an owned account.
- `models.save` imports that route recipe as a live model file. `models.update`
  updates one using `path.profile_id`; old revisions remain available.
- `playground.run` accepts `body.config`: the route recipe plus `payload`,
  `provider_account_id`, and `save_on_success: true`. For automatic recipes
  use `auto_build: true` with provider/model/capability/incoming_endpoint.
  A terminal successful test saves one reusable route.
- `models.bind` accepts a `models` array, provider account, capability,
  incoming endpoint and target URL. `auto_build: true` builds each provider
  recipe. Optional `router_key_id` restricts that key to the selected models.
- `keys.models` accepts `path.key_id` and `body.profile_ids`. An empty array
  denies all inference models. Selected-model keys cannot manage configuration
  unless explicitly granted `allow_agent: true`. Legacy account-wide keys
  preserve their access.
- `logs.list`, `logs.detail` (`path.request_id`), and `logs.events`
  (`query.after`) expose request progress, polling and sanitized errors.

v16 also provides `POST /mcp`: discover `model_router.operations`, then call
`model_router.agent` with `operation`, `body`, `query`, and `path`. Existing
`model_router.inspect` and `model_router.test` remain available. Test and
inference operations invoke the provider and may incur usage charges.

No arbitrary generated code is executed by v16 model recipes. Schemas,
mappings, static/default parameters, polling and output normalization are
data stored in SQL and loaded per request. This covers model-specific payload
injection without adding FastAPI routes for every model.

## Check model routes

Use `models.check` to check saved capability routes before running inference. The optional
`query.public_id` limits the check to one client model. A saved model name can have
both `images.generate` and `images.edit` profiles, including different provider model
IDs. Report a missing schema or unresolved binding in the check result. Use the
Playground for an inference test with explicit paid-call confirmation when applicable.

Use `keys.usage` for an owned key's totals and ten-minute intervals. Use `logs.detail`
for the specific trace and `media.get` to inspect an owned retained output. Run
`models.check` again after a repair and record the validation in the maintenance note.

## Log-linked repair sessions

Call maintenance.session with request_id or a message. It returns a conversation_id
immediately. Read maintenance.conversations with query.id set to that value to see
progress and saved messages. Send another turn with conversation_id. Set
repair_enabled to true only for an authorized mutation turn. Media from the linked
request is considered only when include_media is true. Image attachments, sampled
video frames and local audio excerpts are labeled by what was supplied. Existing
maintenance.status reports source patch validation and rollback after a restart.

## Settings and named routes

Retrieve the authenticated Tank schema before changing settings. Use settings.read for the current values and definitions. Use settings.test with a group name and proposed values to run a local validation. Only request an upstream upscaler test with explicit authorization. Use settings.save for an agreed change with validation and rollback notes.

Use routing.models.list for the saved bindings and policy. Use routing.models.test to preview ordered rules without inference. A rule may select only a saved route already bound to its capability. Preserve existing policy when changing unrelated fields. For an image preflight failure, report the request and repair references and whether a provider job was submitted. A schema refresh does not require another inference call.

## Verify model setup

Retrieve the authenticated Tank schema and the selected provider catalog. Use models.verify with an account_id and proposed routes to check advertised model capabilities. Distinguish a catalog check from an inference test. Use one public model ID for native Chat Completions and Responses and keep supported capability evidence with the saved model. Treat missing vision metadata as unverified.

## Composed routes and vector collections

Use the authenticated Tank schema to locate models.compose and vector.search. Distinguish verified catalog capabilities from inference-tested routes. A combined model has one public ID and a capability binding for each configured endpoint. When querying an indexed collection, use the calling account's collection and the selected vector model.


Use GET /api/v1/results/{tank_result_id}?index=0 or /v1/results/{tank_result_id}. Send the SAME Tank key. The zero-based index selects a specific output. Optional format values are image, metadata, url (key still required), and b64_json. The primary normalized image is encrypted on disk for ten minutes by default, or 30 days when retained. Provider originals and temporary signed links are separate. Uncached third-party passthrough URLs and old logs do not automatically gain this index. MCP view_image returns actual pixels up to 32 MiB. A vision-capable client must consume the tool result. No inspection or retry should be claimed on missing pixels.

Workspace → Tools supports restricted Python expressions over text. This is not unrestricted Python execution on the host. A named expression may send text to one allowed /v1 chat model with explicit inference confirmation. The error template returns log evidence for the calling LLM to explain. The image verification template returns bytes for comparison by a vision model. Do not regenerate to inspect.

Admin → Check updates and the updates.check agent operation compare signed inventories. Activation stays with the Linux operator. See the installer guide.
