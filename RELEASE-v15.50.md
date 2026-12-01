# 4My Model Router Proxy v15.50 — Trixie

Build tag: `v15.50-trixie-edge-schema-prompt-controls`

## Fixes

- Image geometry now uses a 15/16 working edge under the client's maximum and preserves exact aspect ratios. For a 16,384-square client cap, portrait 9:16 resolves to 8,640×15,360; at 4,096 it resolves to 2,160×3,840.
- WaveSpeed geometry is now schema-authoritative. Seedream Lite Edit receives its supported `size` field; undeclared generic geometry fields are not injected.
- Added opt-in internal prompt assistance, restricted to administrator-allowed model IDs. The default is off; query override is `enhance=on|off`. It does not run for raw provider-payload mode and preserves the proxy-generated IMB block.
- Added an optional per-user image request limit. Default `0` disables it; window is configurable.
- The UI version label and health version identify this build.

## Important provider limitation

The router can send the requested dimensions, but cannot force a provider/model to return those dimensions. Verify the actual output-file dimensions in the provider response/log after testing. WaveSpeed's published Lite Edit schema accepts a `size` field, while its feature description also describes output up to 4K; schema acceptance alone is not proof of 15K output support.

## Defaults

- Prompt assistance: off; no model IDs allowed until configured.
- Image rate limit: off (`0`).
- Provider and client image delivery remain unchanged.
