# 4My Model Router Proxy v15.39-learned-playground-routes

The Playground now displays three real model sources together: built-in local
audio/embedding models, the signed-in user's saved router models, and every
successful learned provider route recorded by the proxy. Selecting a learned
route loads its proven provider model, capability, image field, and parameter
recipe. If the user has a matching saved provider account, it runs immediately;
otherwise Advanced setup explains which account is needed. A completed learned
route becomes one reusable per-user router model rather than a duplicate.

The authenticated MCP/agent interface now exposes `models.learned_routes` and
can call `playground.run`. It can inspect working routes, save a model binding,
and run an explicitly confirmed provider test; it still cannot read provider
secrets or execute arbitrary server code.
