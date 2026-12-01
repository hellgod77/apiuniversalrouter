# 15.6.3-r5.3: lossless return fast path

Fixes a repeated paid-generation delivery timeout observed on Trixie port 8766.
When the provider already returns a large image (8 MP or more), lossless output
is enabled, and the proxy is preparing the alternate URL channel without an
explicit URL-format override, the proxy now preserves the provider bytes and
their actual extension instead of re-encoding the image to lossless WebP.
Explicit URL-format controls still take precedence.

This avoids the high-CPU secondary encode that added 18–45 seconds after
provider completion. It does not alter prompt-based request handling, provider
submission/retry behavior, source image bytes, or the base64 channel.
