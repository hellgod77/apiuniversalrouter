# 15.6.3-r5.20.9

The Internal LLM page uses one settings form. Pick a configured chat model or enter the URL and optional key for an OpenAI-compatible endpoint. Changing the manual connection loads its model list. The picker also accepts an exact model ID when the model is absent from the list. Advanced settings contain API format and system prompt.

The Tool Library provides templates for router health, saved models, request logs, retained images, and key usage. An administrator can describe a tool in plain language, review a draft created with the Internal LLM, and save it. Common OpenAI model fields appear as selectable form controls with editable defaults.

The release keeps the existing database and audio configuration. Revert on Trixie by removing the r5.20.9 service override, reloading systemd, and restarting the port 8766 service and its managed audio workers.
