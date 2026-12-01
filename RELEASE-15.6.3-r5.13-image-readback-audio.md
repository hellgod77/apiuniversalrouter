# 4My Model Router 15.6.3-r5.13-image-readback-audio

This Trixie-only revision repairs two gaps in the previous release.

## Changes

- AI review now reads this request's still-live encrypted image cache when long-term image retention is off. Review remains scoped to the already-authorized request owner and reads only unexpired output media.
- The URL media cache can live under the persistent data directory, so a versioned application upgrade does not orphan image URLs or interrupt later reads. The Linux installer configures this by default.
- New image URLs use a 128-bit random suffix.
- Edge TTS voice discovery serves its public voice catalog when a client omits or supplies an unrelated/stale credential. Speech generation and user-owned cloned voices still require the correct Tank key.
- The app's virtual environment is installed inside the versioned application directory. Runtime databases, encryption keys, logs, and media remain in the separate persistent data directory.

## Verification and limits

- Offline tests cover repeat image downloads, request-scoped AI review image lookup, and Edge voice discovery with a mismatched credential.
- No paid provider generation was submitted.
- Local Nvidia inference was not verified on this Trixie host.
- This release does not add the unfinished skills index/retrieval system or standalone encrypted virtual-disk cache.
