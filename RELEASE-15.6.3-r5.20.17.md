# 15.6.3-r5.20.17

- Add provider models directly from Models or Cloud routing. A Chat Completions and Responses selection saves one model profile and the requested URI selects the native upstream API. Saved model cards group earlier bindings that share a client name.
- Show capabilities from the selected provider catalog or SDK. Flag vision from published image input metadata. Models with missing capability information offer manual setup and an unverified state.
- Check connection access, model IDs and advertised capabilities at Save. Configuration checks and live inference remain separately labeled. Open Playground from a saved model to exercise a live provider route.
- Use full-width Discover models, Saved models, Combined models and Learned routes tabs with links to related actions. Keep provider connections and Internal LLM in their own tabs. Open Router AI from setup and route checks.
- Store MiniLM weights in the router's persistent state directory. Show MiniLM, local audio engines and available worker memory data on Status.
- Test a private clone through an installed compatible local engine. Open the completed speech preview from its request log during the existing one-hour preview window.

The update retains the existing account database. For an upgrade from a version whose MiniLM cache lived in its source folder, copy the previous release's data/embeddings directory to embeddings within the persistent state directory before restart. An explicit TANK_EMBEDDINGS_CACHE_DIR takes precedence.
