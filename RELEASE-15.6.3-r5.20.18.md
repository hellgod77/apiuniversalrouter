# 15.6.3-r5.20.18

## Compose a model

Open Models → Build combined model, or Use in combined model on an upstream model card. Enter the client model name and select one source per endpoint. Each source can use a saved model, a local engine, or a separate provider connection. Prepare a WaveSpeed generation profile and a Replicate edit profile under the same client model name, for example. Decisions is available as a provider-specific JSON relay when the provider exposes that endpoint.

The picker can look up an exact Replicate owner/model ID and read its published schema when paginated discovery misses it. Save verifies available catalog evidence and creates the bindings in one transaction. Advanced setup retains fallback and routing rule controls.

## Relay

Chat Completions and Responses each retain their client response format. Relay sends provider-native SSE through when the formats match. For upstream JSON or converted responses, requested streaming uses client-format events emitted after the upstream returns the result. The model's actual context limit still applies. The existing deterministic response cache remains separate from the vector index.

## PostgreSQL vector storage

Open Admin → Vector storage. Choose an embedding model and dimension, enable the store, and save. The first successful setup pins the model and dimension in the index. To change either, create a separate vector schema and rebuild the documents. For a different PostgreSQL server, enter its connection URL after a database administrator enables pgvector.

Use the usual Tank base URL and API key with model tank-vector-embed in Open WebUI's OpenAI embedding settings. The vector store caches exact input embeddings for the enabled model and account. Tank also offers account-scoped document upsert and similarity search at /api/v15/vector/{collection}/documents/{document} and /api/v15/vector/{collection}/search. Supply text in the JSON body. Open WebUI can continue managing its own document database independently. Schema names default to tank_vectors and can be set through TANK_VECTOR_SCHEMA.
