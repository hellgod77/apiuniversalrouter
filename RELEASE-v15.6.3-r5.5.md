# 15.6.3-r5.5: permanent scoped agent links

- Removed the 5/10-minute invitation expiry.
- Each generated agent link creates a permanent Tank API key scoped to read-only or full access.
- The Markdown guide provides MCP/API URLs and a separate credential download URL. The JSON key file can be downloaded once.
- Agent keys are normal account keys: they appear in key management, can be revoked there or from Agent access, and are recorded in the audit/agent logs.
- Invitation and credential URLs are redacted from access logs; Markdown and credential responses are marked no-store and no-referrer.
