# 4My Model Router v15.45 — Public Media URL Recovery

Build tag: `v15.45-public-media-url-404`  
Dashboard tag: `dash-v15.45-public-media-url-404`  
Control plane: `control-v15.45-public-media-url-404`

This release fixes the router-side 404 when a returned image link points at an
internal hostname and is later reused as an edit input. Tank media URLs are
recognized by their `/<provider-slug>/images/<filename>` path. The router first
resolves retained bytes from its encrypted local media store, without making an
HTTP request to the hostname embedded in the URL. When a public URL is needed,
the origin and mount prefix are rebuilt from the request's forwarded reverse-
proxy headers while preserving the media's provider slug.

Non-Tank provider URLs are left alone. Expired or absent retained media is not
pretended to be available; ordinary provider URL fetching and errors remain in
place. OpenWebUI attachment/file IDs are a separate file-store concern and are
not handled by this router change.

The release keeps the v15.44 audio/video logging, local audio diagnostics, and
streamed remote TTS behavior. It does not change provider adapters or the
existing database schema.
