# 15.6.3-r5.20.11

- Serve the dashboard from compact telemetry instead of decoding retained inference records on the request path. Expensive refreshes run in the background. Model lists can use the current catalog during discovery.
- Cache eligible deterministic, non-streaming cloud text responses in a bounded encrypted SQLite cache. The existing encrypted media store remains separate.
- Send generation requests carrying source images to compatible edit routes. For owned models, enable validated image input repair to reuse exact image-field and dimension constraints in SQLite. The schema must support the chosen field for it to be learned.
- Add optional ordered model fallback for confirmed technical preflight errors and a configurable native image response deadline. If a tracked request outlives the deadline, the 504 response includes its request ID for checking Logs before retrying.
- Optional Tank prompt enhancement and source vision are separate settings. Provider policy refusals should be surfaced without rewriting the request to defeat provider enforcement.
- Show API key usage totals, including reported tokens, and let owners remove inactive keys from their key list while retaining audit history.
- Organize Cloud Routing around provider model discovery and saved route profiles, keep navigation icons available when the sidebar is collapsed, and provide a floating contextual Router AI button for administrators.
