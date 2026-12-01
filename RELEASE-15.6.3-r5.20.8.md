# 15.6.3-r5.20.8

- Cloud Routing exposes Internal LLM selection for discovered text models, existing saved profiles, and manual model IDs. Manual endpoints can fetch their model list, and saving a custom model ID does not require it to be advertised.
- Playground runs local engines, saved profiles, named router models and draft provider routes. Select the operation for a multi-capability model, discover upstream models and input fields, inspect returned media and open the matching log or AI diagnosis. A successful draft can be saved for reuse.
- Configuration forms provide typed controls for provider parameters and request overrides. The EXIF form can embed selected metadata in returned PNG, WebP and JPEG files.
- Audio supports the prefixed speech voice list alias and can grant inference to a key separately from management write access.
- Workspace allows scoped aliases for the built-in read operations exposed to tools.
- Internal AI diagnostics report the upstream HTTP status and distinguish it from inference failures.

The installer uses the settings and state directory configured for the selected installation. The ZIP contains source and installer files. Live settings, credentials, logs and media are excluded.
