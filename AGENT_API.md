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
