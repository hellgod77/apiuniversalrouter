# 15.6.3-r5.20.13

- Expand request summaries and AI review in the log row. Fetch summary metadata on expansion, full JSON on demand, and media only when opening its preview or lightbox. The preview includes a direct original download.
- Convert Moonshine voice references without saved transcripts with local speech recognition before initializing the clone. Report queue, transcription, loading, synthesis and encoding phases.
- Show speech, transcription and Playground requests immediately in Tasks. A task can reopen its original screen or jump to the request log when the server assigns an ID.
- Scope console audio trace visibility to the authenticated owner and correlate worker stages with the originating task. Return one request ID header from Playground.
