# 4My Model Router v15.51.0 — Trixie geometry and navigation fix

This tagged Trixie release keeps the existing provider and routing behavior while correcting two client-visible issues:

- Image geometry now consistently derives from the client boundary and requested/source aspect ratio. A 16,384 square client cap with 9:16 output resolves to 8,640×15,360; no provider/model-specific maximum-edge override can inflate it.
- Main navigation remains pinned, and nested section tabs wrap within narrow screens instead of requiring a horizontal scroll strip or running beyond the viewport. The existing charcoal/green palette is preserved.

No prompt reconstruction instructions were added to the proxy. Provider-specific schema translation and retry behavior remain unchanged in this release.

Before enabling paid image tests, verify the request trace records the chosen client boundary, aspect ratio, computed target, and exact provider payload. The geometry regression tests cover ordinary generation and edits using the same core function.
