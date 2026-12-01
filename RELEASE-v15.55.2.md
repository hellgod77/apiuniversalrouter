# 4My Model Router v15.55.2 - Aspect-First Edge Geometry

Build tag: v15.55.2-aspect-edge-geometry
Dashboard tag: dash-v15.55.2-aspect-edge-geometry

- Client width/height now act as strict per-edge ceilings by default, with
  1/16 headroom. Explicit 9:16 examples: 4096x4096 -> 2160x3840,
  8192x8192 -> 4320x7680, and 16384x16384 -> 8640x15360.
- Aspect ratio is selected from an explicit request first, then the first
  reference image. Source pixel dimensions and megapixels remain metadata and
  are never reused as an output budget.
- edge_lock=0 opts into the historical square pixel-area budget. Explicit
  megapixel/resolution values and provider size tiers retain their own handling.
- No provider-specific maximum is hardcoded. Without client dimensions the
  request keeps native geometry; source megapixels are not a fallback target.
- Includes v15.46 JSON IMB validation and bounded provider parameter retries.

All checks are local/mocked; no billable provider generation is used.
