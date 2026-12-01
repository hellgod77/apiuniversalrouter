# 15.6.3-r5.4: independent generations and request rate limit

Every distinct inbound image request now has its own identity. Matching prompt,
source, provider, model, and API key no longer cause results to be reused or
simultaneous requests to be coalesced; each request submits its own provider
task. This does not change provider retry handling within a single request.

Added an account-scoped image request limit in Administration settings. It
defaults to 8 requests per 300 seconds; setting the count to 0 disables it.
Requests over the configured limit receive HTTP 429 with Retry-After.
