# 15.6.3-r5.20.12

- Replace the upstream picker with a responsive capability checklist. One public ID can have separate generation and edit bindings. WaveSpeed siblings resolve to the appropriate upstream IDs, and existing routes keep their settings on repeat import.
- Use the provider's published image field where available, with an editable field and schema lookup for edits. Import selected capabilities in a single database transaction.
- Open related settings from endpoint details. Switch a saved model's generation and edit operations directly in Playground. Switching to generation clears a previously attached edit source.
- Load compact text rows for logs and live progress. Open a selected request for payloads, media previews, originals, download and AI review. The list transfers no media.
- Add a per-key 10-minute chart and expose the same buckets in existing API/MCP usage results.
- Add saved-route configuration checks to the console and MCP, and verify the console status and model catalog before reporting a source repair as healthy.
