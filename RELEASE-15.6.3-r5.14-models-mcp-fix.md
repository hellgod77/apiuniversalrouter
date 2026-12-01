# 4My Model Router 15.6.3-r5.14-models-mcp-fix

- Fixed global `/v1/models` catalog merging that raised `NameError` and returned HTTP 500.
- Catalog entries for one model now merge supported capabilities into a single model record.
- The existing authenticated `/mcp` Streamable HTTP endpoint remains the MCP path; module lifecycle and per-user module grants are not implemented in this release.
- Verification: focused regression test passed; deployment health and model catalog endpoints are checked after cutover.
