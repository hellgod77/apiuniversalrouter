# 15.6.3-r5 — Visible local model installation

- Added an administrator-visible Install local MiniLM embeddings action to Models, with status, background progress polling, and an audited install request.
- Installation downloads and verifies the local 384-dimension FastEmbed model, leaves weights cached on disk, and releases model RAM after verification.
- Moved Moonshine, Pocket TTS, and installation-log controls to the top of the Models audio section.
- Port 7555 production service is outside this release scope.

## Verification

- Python compilation and JavaScript syntax checks passed. Port 8766 restarted and reports this release tag; production port 7555 remains active. The installer itself was not run, so no model download was triggered.
