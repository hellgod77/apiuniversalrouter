# 4My Model Router v15.53.0 — Trixie IMB JSON instruction separation

This Trixie-only revision preserves the v15.52.0 dashboard and adds a tagged,
separate instruction contract to the existing JSON IMB block.

- The provider-facing creative prompt no longer receives proxy-authored prose
  for image tags, reconstruction guidance, or generic safety boilerplate.
- Every generated edit IMB block contains `instructions` and
  `internal_instructions` string fields, empty by default.
- A client skill may supply `instructions` in its incoming JSON IMB block. The
  proxy discards stale measurements and rebuilds the filename/tag/source data,
  while preserving that field. Client-supplied `internal_instructions` is
  ignored.
- When existing per-model prompt enhancement is enabled, the internal LLM is
  asked for structured JSON. It may return a rewritten creative prompt and
  optional guidance, but guidance is written only to
  `internal_instructions`; it never becomes creative-prompt prose. Legacy
  plain-text LLM replies remain accepted with an empty internal field.
- The UI-visible release tag is `v15.53.0-trixie-imb-json-instructions`.

Provider API compatibility note: providers expose a single prompt string for
this path. Therefore the proxy appends the fenced JSON IMB object at the end of
that string; it does not claim a second provider-side prompt channel. The
creative prompt remains distinct from the JSON in the serialized content.

No paid image-generation request is used by this release's validation.
