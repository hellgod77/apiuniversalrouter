# 15.6.3-r5.10-edge-voice-discovery

Fixes unauthenticated Open WebUI GET requests to `/{provider}/v1/audio/voices`. Public voice catalog discovery is read-only and may be anonymous; any supplied invalid authorization is still rejected. Private user voices remain owner-scoped and are not included for anonymous requests. Speech generation continues to require a valid Tank key.

Built from r5.9 log-center. No database migration. Deployed only to Trixie port 8766.
