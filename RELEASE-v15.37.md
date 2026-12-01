# 4My Model Router Proxy v15.37-playground-rag-foundation

This release preserves the existing v15 control database, encryption key,
provider accounts, router keys, request history, retained media, and local
audio data. It is an additive UI and local-embedding update, not a database
reset or a RAG migration.

## What changed

- The visible version is `v15.37-playground-rag-foundation` in the router,
  dashboard, and control-plane status responses.
- Playground now starts as a normal model test: choose a capability and a
  saved model, enter a prompt or text, optionally select a target size,
  response format, count, and one input file. The provider mapping and raw JSON
  remain available under **Advanced provider setup and JSON** for genuinely new
  or unusual models.
- A successful draft with a saved provider account saves one reusable model
  profile. Running the same provider/model/capability again updates that profile
  instead of creating a duplicate.
- The playground accepts exactly one source-file field. This fixes browsers
  treating duplicate file controls as a collection and failing to send the
  selected image or audio file.
- The Agents & diagnostics navigation item now uses the same navigation-button
  styling as the other console tabs.
- `/v1/models` advertises a local CPU embedding model:
  `sentence-transformers/all-MiniLM-L6-v2`.
- `POST /v1/embeddings` accepts that model using the standard router key and
  implements the OpenAI embedding response shape. The contract is fixed at 384
  float dimensions; it also supports `encoding_format: "base64"`. The model is
  downloaded lazily to `data/embeddings` on its first request, or to the
  directory set by `TANK_EMBEDDINGS_CACHE_DIR`.

## Intentional limits

This is the embedding foundation, not a claim that a full RAG service is
already present. The next RAG layer needs separate collections, document
ingestion, access scope, reindex jobs, and a shared remote-vector-store choice
for high availability. It must use the same model and vector dimensions as any
OpenWebUI knowledge connection.

File transcription and normal TTS remain complete-file HTTP operations. They
return when the worker finishes; real-time streaming requires a separate
chunked TTS or realtime transcription protocol and is not faked by this build.

## Safe installation

Overlay program files only after active provider work is clear. Preserve all
SQLite files and their `-wal`/`-shm` companions, the encryption key, `runtime/`,
retained media, logs, provider credentials, and the existing virtual
environment. The application launcher installs the added `fastembed`
dependency on restart when package sync is enabled.
