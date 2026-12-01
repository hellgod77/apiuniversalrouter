# 4My Model Router v15.47 — Model-Max Aspect Target

Build tag: `v15.47-model-max-aspect`  
Dashboard tag: `dash-v15.47-model-max-aspect`  
Control plane: `control-v15.47-model-max-aspect`

This release corrects target resolution selection for image edits:

- Source image dimensions and megapixels remain metadata; they no longer cap
  an explicit request for the selected model's highest supported output.
- For WaveSpeed `bytedance/seedream-v5.0-lite` edits, an explicit “highest” or
  “maximum resolution/megapixels supported by the model” request with no
  explicit target uses the 8192-pixel model edge. A 9:16 target is 4320x7680 (15/16 edge headroom).
- A client-supplied width and height continue to define the pixel-area budget.
  For example, 4096x4096 plus 9:16 resolves to 2880x5120, matching prior
  successful routing behavior. `edge_lock=1` opts into strict edge ceilings.
- Numeric megapixel overrides and explicit resolutions remain authoritative.
- Provider-reported dimension limits may down-fit a rejected request while
  preserving its aspect ratio; no provider call is made during local tests.
- Retains v15.46's XML IMB validation, aspect-token cleanup, and public media
  URL recovery.

All geometry and IMB changes run in the shared request planner used by provider
slugs and global OpenAI-compatible routes, so the behavior is not OpenWebUI-only.
