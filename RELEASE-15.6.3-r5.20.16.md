# 15.6.3-r5.20.16

## Image processing

Open Admin → Settings → Image processing. Create a preset, select a fit and output format, and optionally set an Apple, Samsung, or custom EXIF profile. Preview the preset on a sample image. Use Test upscaler to check a configured HTTP upscaler explicitly. Pillow can fall back if that upscaler is unavailable. Existing retained provider originals are available separately.

Set a default here or assign the preset to an image Model profile or a named Tank router model in Cloud routing. The per-model selection wins over the default. Presets use the request's target dimensions when available. The existing IMB fit remains under Image metadata for older configurations.

## Technical repair

Technical repair starts off. Admin → Settings → AI repair enables it for supported native image adapters globally, including direct passthrough. Otherwise enable it on the selected Tank image route. Set up to six schema checks and optionally enable pre-submit prompt rewriting. Managed retries require a verified mapping or a configured eligible fallback before the first paid submission. If a schema is unavailable, a background check can record the verified field in SQLite. The client receives a retry interval and request and repair references. The background check will only fetch schemas. A failed paid prediction, authorization failure, or moderation rejection is terminal.

Each settings section has an on-demand test and can open a saved AI repair session. Settings saves validate the selected section and verify persisted values. Preview tests use synthetic image data. An upstream upscaler test runs only when explicitly selected.

## Named routing and media delivery

Under Cloud routing → Router models, bind saved routes and open Ordered routing rules. Each rule selects a capability, optional match text, and a bound route. Rules run in order. Preview a sample in the form. A matching rule can add an instruction to a text or image request.

Cloud image delivery preserves absolute media URLs. The response's image URL and base64 can refer to the same final bytes. Fetching a URL does not consume its encrypted cache entry.
