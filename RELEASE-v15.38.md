# 4My Model Router Proxy v15.38-local-embedding-playground

This small follow-up makes the local embedding runtime testable from the
browser Playground without a provider account or a fabricated provider profile.
Selecting `sentence-transformers/all-MiniLM-L6-v2 · local CPU embeddings`
chooses the router's local `/v1/embeddings` path and uses the signed-in user's
router key internally. The user never sees that key and no paid provider is
called.

This retains all v15.37 changes and preserves existing databases, encryption
keys, accounts, keys, retained media, logs, and audio runtime files. It is not
a completed RAG implementation; it is the local embedding foundation that a
RAG collection/index layer will use.
