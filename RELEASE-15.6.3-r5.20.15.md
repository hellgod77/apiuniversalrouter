# 15.6.3-r5.20.15

- Recover WaveSpeed edit schemas from the public schema or authenticated model catalog with faster recovery after failed lookups. Check for a verified edit sibling, reuse exact-model fields learned from valid submissions, and allow explicit schema refresh. Unknown mappings still stop before submission.
- Add Fix it in log details and Workspace repair sessions. Browser and MCP share asynchronous saved session progress, tool calls, Chat Completions and Responses support, and the existing staged source repair and rollback. Opt-in diagnostic inputs can include returned images, a retained video frame, or a transcript from the local Whisper service.
- Keep Replicate terminal failures distinct from polling failures. Recheck the same accepted prediction up to six consecutive transient lookup failures. Provider moderation remains terminal.
- Improve audio capability diagnostics and let Whisper choose an automatic supported precision after switching to CUDA. Report incompatible explicit precision selections. Pocket TTS reports its actual PyTorch CUDA availability and Moonshine remains CPU-only.
