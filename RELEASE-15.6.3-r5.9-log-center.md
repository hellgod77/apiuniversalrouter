# 4My Model Router 15.6.3-r5.9-log-center

- Reflowed Logs cards before the viewport narrows, removed the nested log-list scroll surface, and added compact numbered pagination.
- Added request type filters for images, video, text-to-speech, speech-to-text, text/chat, and other requests.
- Added separate searchable MCP/agent, service/CLI, and inference-capture sources; request logs remain the default.
- The application log reader now follows TANK_PROXY_LOG; bounded inference captures are available to admins through agent.system authorization.
- Per-request AI review continues to request the selected account's retained images; agent guidance documents the user-owned logs-to-media.get vision path.
- Standard captures retain credential redaction; request prompts and parameter structure remain searchable.
- 7555 remains on v15.55.2. This revision targets the Trixie 8766 service.
