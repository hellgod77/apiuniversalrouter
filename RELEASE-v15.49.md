# Tank v15.49 — Trixie image return and geometry fix

This revision targets the Trixie v15 service only.

- Enforce the client's supplied width/height bounds as absolute geometry caps.
  Aspect-ratio fitting no longer inflates the longest client edge.
- Emit one separated, fenced JSON IMB block for edits with explicit target
  geometry. It includes ordered `@imageN` aliases and proxy-assigned filenames;
  unavailable values are omitted. Edits without an explicit target remain
  provider-native and get no synthetic IMB target.
- Use PNG/JPEG for default `b64_json` returns because that field carries no MIME
  type and WebP was not consistently inspectable by vision clients. Explicit
  return-format choices and passthrough remain respected.
- Keep the release/version tag visible in the sticky dashboard header.

No provider call, provider account, API key, database schema, or user data is
changed by this release.

Validation is limited to offline geometry, prompt-block, output-format, and
application regression tests. Provider-side upscaling remains model/provider
behavior and is not asserted by these tests.
