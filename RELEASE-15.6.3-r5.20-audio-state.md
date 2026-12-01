# 15.6.3-r5.20.1

- Fixed misleading audio availability: disabled audio remains visible, with a prominent enable switch and per-engine installed state; saved TTS/STT defaults are selected for previews.
- Applied the audio enabled flag consistently to bundled workers and direct Edge/Whisper routes. Disabled requests return HTTP 503, with the original local status preserved through the shared OpenAI error wrapper.
- Installation tasks include their actual install-log tail and return to Local inference from the task indicator.
- Persisted audio voice files and worker/install logs under the router data directory instead of versioned source directories, with a first-use migration of existing voice/log data.
- Fixed the oversized LocalAI startup checkbox; it now uses a compact inline checkbox with its label. Startup state is read from systemd rather than a stale configuration flag.
- Verified all five engines through Tank: Edge, Moonshine and Pocket TTS produce WAV files; Faster Whisper and Moonshine STT transcribe the same sentence correctly.
- Included the previously staged version-independent mandatory image-review skill. Open WebUI generation/edit integration remains unverified because the target client was not identified; API vision tests are not presented as client verification.
- Only Trixie Tank service on port 8766 was updated. Existing cloud discovery/model routing and the managed LocalAI runtime are retained.
