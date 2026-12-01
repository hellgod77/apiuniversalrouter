# 4My Model Router Proxy v15.34-agent-access

Includes all v15.33 agent/diagnostic functionality. Fixes a route-order collision found in live verification: `/api/v1/models` was being interpreted as a provider slug named `api` and returning an empty catalog. `/v1/models`, `/api/models` and `/api/v1/models` now use the same discovery handler and authentication rules.

Provider execution, query overrides, image geometry, media normalization, timeouts, existing databases, credentials and retained files are unchanged by this correction. The GUI and health/API responses display v15.34-agent-access.

Linux validation: 140 tests and 11 subtests passed. No paid upstream generation was submitted. See RELEASE-v15.33.md and docs/agent.md for access setup; the full RAG/embedding and HA/migration roadmap remains separate.
