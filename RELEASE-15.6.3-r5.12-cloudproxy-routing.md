# 4My Model Router 15.6.3-r5.12-cloudproxy-routing

This tagged build advances the Trixie experimental service on port 8766.

## Included

- Persistent, cross-worker Tank-account API and image rate limits, with administrator-configurable limits and per-model/router overrides.
- Isolated `/api/cloud/v1` model discovery and request routing. A model appears there only when its saved profile or router is explicitly marked for cloud exposure.
- Per-model AI interception choices (`none`, request, response, both) and stream delivery policy, persisted with the profile. The default remains no interception.
- Completed task progress remains available in the top task panel until cleared; task details are viewable there. Audio configuration labels now clearly distinguish STT recognition from TTS generation.
- Safe upgrade migration for the account rate-limit table, including databases created before identity hashes were added.
- Linux systemd installer for Debian/RHEL families and a PowerShell helper that deploys the ZIP over SSH.

## Preservation and boundaries

- The deployment uses a versioned sibling directory and preserves the existing database, encryption key, logs, and media store.
- Only Trixie's 8766 service is updated. The 7555 service is a separate production process and is not modified.
- No paid image/audio generation was run for verification.
- The AI interception feature requires a configured internal LLM; it fails open if the LLM is unavailable. It is off by default.
