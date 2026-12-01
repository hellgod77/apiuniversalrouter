# 4My Model Router v15.46 — Aspect Cap and XML IMB Fix

Build tag: `v15.46-aspect-cap-imb`  
Dashboard tag: `dash-v15.46-aspect-cap-imb`  
Control plane: `control-v15.46-aspect-cap-imb`

This release fixes two image-edit failures observed on v15.45:

- Client width and height are treated as hard per-edge ceilings by default.
  Aspect fitting uses the largest exact-ratio canvas inside those bounds. A
  4096x4096 budget at 9:16 becomes 2304x4096 rather than 2880x5120, which
  exceeds providers that cap each side at 4096. `edge_lock=0` remains an
  explicit opt-out for clients that intentionally want pixel-area behavior.
- The final edit guard validates the factual XML `<imb>` block that the plan
  builder emits, rather than requiring obsolete Markdown headings. This
  prevents valid image edits from being rejected before provider submission.
- A valid aspect command is retained when a client also appends a recognized
  dangling `--ar flag` token; the stray token is removed. A request with no
  valid aspect command still receives a clear 400 validation error.

These rules apply in the shared request planner used by provider slugs and
global OpenAI-compatible routes, not only to OpenWebUI. Existing 15.45 public
media URL recovery, providers, database files, and schema remain unchanged.
