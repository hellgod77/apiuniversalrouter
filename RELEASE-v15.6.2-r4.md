# Tank Model Router v15.6.2 r4
Build tag: 15.6.2-r4-image-readback
Target: Trixie experimental service on port 8766; stable 7555 remains untouched.

- Honors `response_format=b64_json` as inline-only by default for OpenWebUI-compatible responses; explicit return-channel controls still override it.
- Keeps generated media readable on repeated GET/HEAD requests, including after in-memory eviction; encrypted retained files are not consumed or shortened by retrieval.
- Excludes dashboard `/api/v15/status` and `/api/v15/logs*` polling from API request audit rows, while retaining client `/v1/*` and operational API audit records.
- Preserves existing instance data; no historical rows or keys were removed.

Validation: four offline regression tests passed without provider calls. A paid end-to-end OpenWebUI generation was not run. OpenWebUI stores the resulting image as its own attachment; a later vision turn must include that saved attachment in its request.
