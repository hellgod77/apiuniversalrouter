# 4My Model Router v15.43 — Diagnostic Chat and Reliable Image Metadata

Build tag: `v15.43-diagnostic-chat-imb`  
This is a new, separately packaged release based on v15.42. It does not replace a running service.

## Changes

- WaveSpeed validation errors that report a shared per-side bound (for example,
  4096 pixels) now trigger the existing single, pre-acceptance retry. The retry
  scales both dimensions proportionally, preserving the requested aspect ratio.
- Image edits append a factual XML `<imb>` block by default. It contains only
  measurable source and target values, omits unavailable fields, and includes
  no reconstruction instructions. Image generations do not receive the block.
- The administrator Delivery and Output settings include a persistent toggle
  for the XML image metadata block. `imb=off` is a URI-level, per-request
  disable override; client skill data cannot re-enable a UI-disabled block.
- The mobile header keeps the exact release tag visible.
- URL and base64 response representations are both included by default, with
  the requested representation first. Explicit return-channel controls remain
  supported; this preserves a fallback when conversion or delivery of one
  representation fails.
- Agents & Diagnostics now provides multi-turn internal-model chat with bounded
  plain-text attachments and an explicit “prepare a fix” action.
- An administrator can opt in to asynchronous AI diagnosis after request
  failures. Each outcome is logged. The diagnostic model cannot execute code,
  mutate settings, or resubmit a provider request that may already be billable.

## Verification

Full test suite: **166 passed**. Tests cover the WaveSpeed 9:16 hard-cap retry,
IMB edit/generation and disable behavior, fallback response channels, chat
history, attachment validation, and version reporting.

## Upgrade notes

Unpack the archive into a new release directory, review your existing service
environment and database paths, then point the service to this release only
after your own staging verification. The package excludes runtime databases,
credentials, captures, generated media, and logs. No live service was changed
as part of preparing this archive.
