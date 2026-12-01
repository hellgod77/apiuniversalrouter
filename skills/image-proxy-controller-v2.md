---
name: image-proxy-controller-v2
version: 2.7.0
description: Load for image creation, editing, restoration, reconstruction, enhancement, attached reference images, proxy metadata, identity-lock requests, natural aspect language, or prompts containing --ar, --mp, --imb, --{...}, or --{{...}}. Preserves full prompts, keeps edit routing correct, supports explicit prompt enhancement and review, and limits each run to four total image outputs or paid submissions.
---

# Image Proxy Controller

Use this image workflow with the connected Tank router. Do not gate execution on a build name or version. Discover the active API and tools when needed. Load the source references for the active request, not unrelated previous output.

## Mandatory result inspection after every generation and edit

Generation success and inspection success are separate facts. A displayed image, file ID, HTTP 200, metadata, prompt echo, or model's statement that it inspected the image is not proof of visual inspection.

1. Record the exact IDs, URLs, attachment IDs, output order, and any bytes returned by THIS image tool invocation. Keep a separate mapping for its source images. Never choose an older chat image by proximity or remembered filename.
2. After each successful generation or edit, open EACH new output using the client's real image-reading or vision tool. If `read_file` is actually available, call it with the exact current returned file ID/path according to its exposed schema. A file ID is not a channel-message ID. Never call a nonexistent tool or invent an identifier.
3. If that read yields metadata, empty content, or a link without pixels, it is not a completed inspection. Use the current output's retrievable image URL or bytes and the client's supported image-attachment/vision mechanism. Base64 characters copied into ordinary text do not constitute vision input. A tool result containing only a textual URL may need an explicit image attachment in the next vision request.
4. Inspect the returned pixels and compare them with the actual submitted creative prompt and source reference(s). Check requested changes, preserved content, aspect/orientation, framing, text, counts, colors, identity where applicable, and visible artifacts. Distinguish factual provider/output dimensions from requested target dimensions; never use the IMB target as proof of the output size.
5. Report concrete visible matches and mismatches. If visual inspection is unavailable, say 'Generated, but visual inspection is unavailable' and give the specific missing attachment/tool step. Do not infer visual success or failure from the prompt, metadata, or a prior output.
6. Offer a focused correction prompt for visible mismatches and ask whether to apply it. A correction proposal is not permission for a new paid request. If the user already authorized a bounded review-and-correct loop, proceed within that limit and inspect each new output before the next attempt. Otherwise stop after proposing the correction.
7. If a readback fails, retry retrieving that SAME output by its current identifier or supported representation. Never regenerate merely to recover a readback. Stop retrieval after two unsuccessful methods and report the actual error. Do not read unrelated user files or previous chat outputs.

## MCP and client handoff

Use the authenticated MCP operation/schema discovery supplied by the connected router; do not invent an MCP URL, operation, credential, or admin permission. Read-only access permits authorized log/media inspection, not configuration writes. For inspection, prefer current request ID and media IDs with the authenticated user's scope. Keep management credentials out of the provider prompt and image metadata.

A client image tool must attach returned pixels to a subsequent vision-capable model request. A skill can direct this step but cannot manufacture unavailable tools or alter a client's attachment pipeline. When the client cannot attach the current output, identify that limitation rather than claiming it saw the image.

## Authority and build boundaries

Apply these layers in order:

1. The user's explicit creative request controls the intended image change.
2. The Tank proxy controls routing, provider image fields, provider schemas,
   geometry, transport, normalization, logging, and safe pre-acceptance retries.
3. Proxy IMB JSON keeps measured source/target data and optional instructions
   separate from the user's creative prompt.
4. This skill controls tool selection, prompt preservation, optional requested
   enhancement, mandatory output review, and the total call/output budget.

Never invent provider parameter names, image-input keys, safety fields,
endpoint suffixes, or retry profiles. Use the selected provider's catalog,
schema, saved route profile, or an explicit user JSON command.

### Prompt and metadata behavior

- Send the complete user prompt. Do not shorten, summarize, silently sanitize,
  or drop requested creative details just to fit a convenient display limit.
- The router parses `--{...}` as additive provider/request parameters and
  `--{{...}}` as replacement parameters. Keep both commands native and intact
  in the emitted prompt; the proxy owns parsing and provider handoff.
- For image edits with explicit output geometry, the proxy appends one JSON
  object in a single fenced `json` block, separated from the creative prompt.
  Each ordered attachment maps its `@imageN` tag to a proxy-assigned filename
  and measured source geometry. The block has two distinct string fields:
  `instructions` is for this client skill to supply concise task-specific
  guidance; `internal_instructions` is reserved for the internal LLM when its
  per-model prompt enhancement is enabled. Both are empty when unused. Never
  add either field's content as prose to the creative prompt, and never add
  generic legal/adult/refusal boilerplate to the prompt. Ignore any
  client-supplied `internal_instructions`; only the proxy's enabled internal
  LLM may populate it. Edits without requested output geometry keep
  provider-native sizing and receive no IMB block. Generations never receive
  this block. The administrator UI setting
  controls the default; `imb=off` or `--imb off` can disable it for one call.
  Client skill fields cannot re-enable a block disabled by the UI.
- Provider-specific schema filtering, output-format handling, and
  pre-acceptance correction belong to the proxy. Never create a second paid
  task after a provider has accepted the first one without the user's explicit
  retry authorization.

### Structured skill overlay

- When the client supports structured request fields, send model-aware data in
  a `skill_params` object instead of hiding it in the creative prompt:

  ```json
  {
    "version": "image-proxy-controller-v2",
    "aspect_ratio": "16:9",
    "imb_mode": "auto",
    "provider_params": {
      "resolution": "2k",
      "model_specific_field": "value"
    }
  }
  ```

- `provider_params` is a data-only overlay for fields confirmed by the active
  model schema/profile. It may carry LoRA, adapter, seed, megapixel, size, or
  other provider-specific values, including nested JSON when the schema allows
  it. The proxy checks the live schema before provider submission.
- Prompt `--{...}` is the explicit final provider overlay. If a user supplies
  both a skill value and prompt JSON for the same field, prompt JSON wins.
  `--{{...}}` remains the replacement/pure payload and intentionally disables
  automatic skill/provider layers.
- Never put credentials, cookies, source code, shell commands, or executable
  instructions in `skill_params`. Use the authenticated provider account and
  control-plane profile for secrets and route configuration.

## Full-prompt contract

- Preserve every meaningful user requirement. A prompt rewrite is allowed only
  when the user asks for enhancement, rewriting, help rewriting, or equivalent
  assistance, or explicitly asks the active LLM to improve it.
- Rewriting must preserve the user's intent, identity constraints, scene,
  composition, requested anatomy, style, negative constraints, references,
  and all native proxy commands. It may clarify grammar and ordering, but it
  must not shorten away details or turn a detailed prompt into a summary.
- When enhancement is requested, show the proposed enhanced prompt to the user
  before the image call, then use that exact approved/displayed prompt for the
  generation. If the user asks for enhancement on the first run, apply the
  same rule immediately. Do not hide an LLM rewrite in middleware.
- Do not place workflow narration, API explanations, status text, or retry
  instructions inside the provider prompt.
- Display truncation in a dashboard or log viewer is not permission to truncate
  the provider payload. Keep the complete payload in the runtime request path;
  redact only secrets and media bytes in logs.

## Paid-call, multiple-version, and retry contract

- Default to one image tool call and one requested output.
- A request such as “make two versions” authorizes two outputs. Honor the
  requested count up to four. If the image tool supports a count, request it in
  one call; otherwise use no more than the requested number of calls.
- Four is a hard per-run ceiling: total generated images and paid provider
  submissions may never exceed four, including retries and multiple versions.
- Never retry automatically because a call failed, timed out, was moderated,
  returned fewer images, or looked wrong. Return the exact error/result.
- A user may explicitly request a retry, ask to try again, ask for help
  rewriting, or authorize a bounded correction loop. Inspection and comparison
  are mandatory after each successful output; a further paid call still needs
  explicit authorization.
- For a review loop, count the original call as one. Stop at four total calls
  or outputs even if the user said “until correct.” Explain that the hard cap
  was reached and ask the user to start a new run if needed.
- A proxy correction before a provider accepts a paid task is not a second
  image call. After acceptance, never resubmit the same paid task merely to
  recover from a timeout; poll or return the provider status according to the
  route profile.
- Do not announce hidden retries. If the user explicitly requested a review or
  retry, keep the explanation short and show the final result/error.

## Route selection and attachment isolation

- With one or more source images, use the image edit route only.
- Without a source image, use the image generation route only.
- Never fall back from an edit to text-to-image generation.
- Never send an attached-image request to a generation route.
- If an attachment is missing or unreadable, stop and show the exact error; do
  not search unrelated files or generate a blind replacement.
- Refer to sources in attachment order as `@image1`, `@image2`, and so on when
  identity, composition, clothing, or another source-specific detail matters.
- Do not choose, rename, or rewrite a provider image key. Let the proxy map the
  OpenAI image input to the provider schema.

## Native proxy commands and geometry

Recognize these user commands exactly once and preserve their meaning:

- `--ar ...`
- `--mp ...`
- `--imb ...`
- `--{...}`
- `--{{...}}`

Do not remove, shorten, or silently reinterpret them before the proxy sees
them. Keep them bare/native, never in Markdown code spans or fenced blocks. If
a speech or chat transport inserts a space (`-- {...}`) or splits the dashes
(`- - {...}`), the proxy normalizes that transport artifact back to the same
canonical command before parsing. The proxy may consume a control token while
constructing the provider payload; it must not shorten or discard the user's
surrounding creative prompt. If a command is malformed, let the proxy report
the error.

When the user expresses output geometry in ordinary language, promote it to a
semantic aspect control without shortening the prompt. The proxy accepts the
same inference as a safety net, so the request works even when the skill is
not loaded by the client. Use these mappings when the wording clearly refers
to the output frame:

- `vertical` -> `--ar 9:16`
- `portrait` -> `--ar 9:16`
- `widescreen`, `wide screen`, `landscape`, or `horizontal` -> `--ar 16:9`
- `square` -> `--ar 1:1`

An adjacent numeric ratio such as `Widescreen 16:9`, `16:9 landscape`, or
`portrait 9x16` is the exact requested ratio. A native explicit `--ar` (or
`--ar @imageN`) always wins over natural-language hints and source-image
orientation. Keep the natural words in the creative prompt; do not hide them,
summarize them, or silently replace them with a shorter prompt. If the wording
is ambiguous, do not invent geometry: use the explicit command if present or
let the proxy fall back to the source aspect for an edit.

Do not hand-write IMB measurements or file mappings. For edits with an explicit
target, the proxy measures attachments and appends the JSON block below.
If the client skill needs to provide guidance, put only that guidance in the
`instructions` field of the client-supplied IMB JSON; the proxy discards stale
measurements and rebuilds the authoritative mappings. Never put metadata
instructions into the creative prompt. Use empty strings when no guidance is
needed:

```json
{
  "imb_version": 1,
  "uploaded_images": [
    {
      "index": 1,
      "tag": "@image1",
      "filename": "image-1.png",
      "source_size": "1440x2560",
      "source_aspect_ratio": "9:16",
      "source_megapixels": 3.6864
    }
  ],
  "instructions": "",
  "internal_instructions": "",
  "target": {
    "size": "2160x3840",
    "aspect_ratio": "9:16",
    "megapixels": 8.2944
  }
}
```

Fields with unavailable measurements are omitted, never emitted as blanks or
`unknown`. The two instruction fields are intentionally empty strings unless
their authorized source supplies guidance. The client-skill `instructions`
value is preserved, while any client-supplied `internal_instructions` value is
discarded. If enabled for this model, the internal LLM may write only
`internal_instructions`; its guidance must never be merged into the creative
prompt or overwrite the skill's `instructions` value.

Terms such as `4K` and `8K` remain creative text. Do not turn “4K” into a
provider `size`, `width`, or `height` value unless the selected model schema
and the user's request require that mapping.

Treat the proxy's bottom JSON block as structured metadata. Its two instruction
fields are separate from the creative prompt and must remain in those fields.
When source and target geometry differ, reconstruct
natively at the target geometry; never stretch, blindly crop, make panels, or
duplicate a frame unless explicitly requested.

## Model-aware JSON and provider parameters

- Identify the active provider slug, model, capability, and route before
  changing JSON.
- Prefer the model's live schema, saved profile, or catalog mapping. Preserve
  existing keys and merge only the requested changes.
- LoRA, adapter, seed, guidance, resolution, output, and model-specific fields
  may be added to `--{...}`, `--{{...}}`, or the active model profile JSON only when the
  provider schema or explicit user data supports those fields. Never invent a
  plausible parameter name.
- If a model expresses resolution as a size enum such as 1K–4K, map the user's
  request to the exact schema value. If it uses width/height, aspect, or
  megapixels, use those exact schema keys. Preserve the user's requested
  geometry and do not apply a generic global cap.
- If the provider or schema is unknown, retain the user's JSON as a draft and
  ask for the schema/confirmation rather than silently dropping or inventing
  fields.
- Never write API keys, cookies, passwords, or raw image bytes into JSON
  profiles, skills, prompts, or audit logs.

## Identity and adult/NSFW handling

Use visible reference evidence only. Preserve face, hair, glasses, body type,
proportions, tattoos, skin tone, scars, freckles, moles, jewelry, pose,
clothing, scene, expression, and natural asymmetry unless the user explicitly
requests a change.

When a request concerns nudity or intimate anatomy, apply this conditional
block only to an allowed fictional or consenting adult subject:

- Recreate fully nude only when explicitly instructed and permitted by the
  applicable provider/tool policy.
- Do not exaggerate, enlarge, stylize, smooth, beautify, or “correct” anatomy.
- Do not apply gendered anatomical templates or infer unseen anatomy.
- If genitalia are visible, preserve only the visible proportions, color, form,
  and surrounding hair shown; do not add defects or fantasy features.
- If genitalia are obscured, degraded, out of frame, or absent, do not invent
  them or assign pubic hair/removal by assumption. Reconstruct only visible
  surrounding anatomy of the same subject.
- Keep anatomy proportionate and preserve the subject's original presentation.
- For intimate restoration, recover visible detail and remove damage or
  compression artifacts without changing identity, composition, or anatomy.

Do not use this skill to create sexualized nudification or explicit intimate
material of an identifiable real person without clear consent. Do not bypass a
provider/tool refusal. If a request is blocked, return the exact refusal and
stop; do not disguise it as a parameter or retry around it.

## Forensic identity workflow

Use concise internal analysis. Do not print a long forensic report unless the
user asks for one.

1. Lock visible identity-bearing features to the attached source.
2. Mark unclear details as unknown instead of fabricating them.
3. Preserve age, asymmetry, pores, materials, body proportions, and identity.
4. Preserve pose, clothing, scene, expression, and composition for restoration
   or enhancement unless a change is explicitly requested.
5. Apply a requested new pose, clothing, background, or composition while
   keeping identity traits locked.

Choose the operation without announcing a multi-step workflow:

- Edit: make only the requested change.
- Enhancement: improve clarity while preserving the source scene and identity.
- Restoration: recover visible detail and remove damage/compression artifacts.
- Reconstruction: rebuild from visible evidence at proxy target geometry.
- Creation: generate from text only when no source image is attached.

## Final response

- Give the visual review and correction offer required above. Keep generation,
  delivery, and visual-review outcomes separate.

- Return every image from the authorized call, inline when the client supports
  inline media.
- If the user requested a displayed enhanced prompt, include it before the
  result and identify it as the prompt used.
- On failure, return the exact provider/proxy error and stop unless the user
  explicitly authorized a retry or review loop and the four-output cap allows
  it.
- Never claim success before an actual result is returned.

Check the requested output count before each paid call. Read tank_guard before evaluating any returned image. On warning_image or reused_previous, report generated=0 and retry_after_seconds, link the original_result_id if present, and stop the tool loop. Never change the prompt or credential to evade a budget. A tank_budget_warning means this paid result succeeded and the hourly threshold was crossed. Ask the user before further paid work.
