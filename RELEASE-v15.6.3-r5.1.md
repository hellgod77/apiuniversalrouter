# 15.6.3-r5.1 — Remove cross-request generation fallback block

- Removed the guard that rejected a generation merely because a matching image edit was still active on the same provider/model family. The 8766 logs showed independent generation requests rejected while request 634fbb5d106e44118517f46ebe3bf360 was still editing.
- Removed the now-unused recent edit-to-generation block state. Independent requests remain isolated by their own FastAPI request and provider execution flow.
- Preserved edit in-flight coordination for duplicate edit submissions; completed edit responses are never substituted for generation responses.
- Port 7555 production service is outside this release scope.

## Verification

- Python compilation and JavaScript syntax checks passed. Port 8766 restarted and reports this release tag; production port 7555 remains active.
