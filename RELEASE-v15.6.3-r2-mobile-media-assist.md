# 15.6.3-r2-mobile-media-assist

Target: Trixie 15.6.3 service on port 8766.

## Changes

- Compact account scope control and mobile log cards; remove the nested log
  scroll behavior and make Top/Bottom target the current request list.
- Add per-request AI review for the signed-in account or the administrator's
  explicitly selected account. Review includes the sanitized trace and can
  include up to two retained output images for a vision-capable internal model.
- Keep retained-media reads owner-scoped for router keys and MCP/API keys.
- Add local/remote selection for Edge TTS and Whisper using the existing
  encrypted OpenAI-compatible backend connection store.
- Add a provider JSON mapper that fills profile fields for human review only.
- Preserve account-specific model profiles, enable flags, and profile deletion.

The AI review and JSON mapper propose analysis/configuration. They do not change
the provider, save a profile, modify source code, or resubmit a billable request.

## Verification

- Python compile check: passed.
- JavaScript syntax checks: passed.
- Targeted control-plane, agent-access, audio-gateway, and media-log tests:
  56 passed.
- Full suite: 203 passed.

## Rollback

Restore /var/backups/4my-model-router-v15.6.3-r2-before-20261028 and restart
only 4my-model-router-v15.6.3.service. The production 7555 service is separate.
