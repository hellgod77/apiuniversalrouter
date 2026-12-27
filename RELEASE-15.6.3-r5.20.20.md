# 4My Model Router · 15.6.3-r5.20.20

## Find a feature

- **Local inference → Installed** lists the engines on this machine. Start or stop Edge TTS and Faster Whisper here. Edge still uses Microsoft's online service. Whisper, Moonshine and Pocket use the machine's own resources. MiniLM provides local embeddings. Open **Available** to install a supported engine. **Engine settings** controls the speech defaults. Some engines download weights on first use.
- **Workspace → Voices** manages private reference recordings. Use **Test voice** to open a compatible installed engine. **Workspace → Saved outputs** keeps speech previews and transcripts for this account. Playback and downloads require a signed-in session.
- **Playground** has separate tabs for model requests, speech, transcription and decisions. Speech and transcription save by default. Clear **Save in Workspace** to keep only the current preview. Use **Tasks** to check progress after navigating away.
- **Cloud routing → Build combined model** maps one name to several endpoints. Bind both image operations. Choose the attachment rule under image options. A generation request with an actual attached image can use the edit route. A description of a picture alone cannot supply an edit reference. Choose the required-source policy to reject missing images before a paid submission.
- **Admin → Settings** loads automatically. **Admin → Image presets** controls image resizing and metadata. Select the preset in your combined image model.

## Decisions

Use the Playground rule builder to try deterministic choices or check endpoint compatibility. The built-in model is tank-decisions. Clients use POST /v1/decisions or /api/v1/decisions with a router key. For a named alias, bind Decisions to Tank rules in the combined model editor. The alias selects the engine. Rules are supplied in each request. They are evaluated in order using case-insensitive contains, equals or starts-with comparisons. A default is required. The compatibility check is also applied when saving model bindings. No LLM or remote provider is needed for these checks.

## Upgrade notes

This version runs the native r5.20 engines. It does not depend on the v17 LocalAI runtime. The control database gains an audio_outputs table. Outputs are encrypted at rest with the existing application key. Limits per account are 200 outputs or 256 MiB in total, with up to 32 MiB per item. Remove saved outputs in Workspace to recover space. Keep your existing encryption key and database together. Do not share them between independent installations.

The session now initializes audio after login. The engine list refreshes when opened. Switching between image generation and editing preserves an attached file. The task history is cleared on sign-out. The phone header and section layout keep task counts and navigation visible.
