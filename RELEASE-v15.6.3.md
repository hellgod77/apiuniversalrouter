# 4My Model Router 15.6.3

Build tag: `15.6.3-r1-unified-workspace`  
Target: Trixie experimental service on port 8766. Stable port 7555 is not part of this release operation.

## 15.6.3-r1 changes

- Adds multiple router keys per account (maximum ten), each independently revocable, with read-only/full access and optional expiry.
- Replaces the embedded agent iframe with a same-theme assistant dialog and moves internal-model configuration into Workspace.
- Moves audio engine controls to Endpoints and removes internal engine ports and URLs from the visible service cards.
- Selects an available loopback port for a managed secondary service when its configured port is occupied; Whisper binds to loopback.
- Adds UI controls for automatic failed-request analysis and bounded diagnostic capture.
- Removes `/tank` from the 8766 systemd environment so reverse-proxy path prefixes are discovered from the incoming request.

## Changes

- When an image edit has no explicit target geometry, the proxy now sends only
  the first attached image's inferred aspect ratio. It does not invent output
  width/height; the provider chooses native size while preserving orientation.
- An explicit prompt/client aspect or size remains authoritative according to
  the existing geometry rules.
- Repeated return-media reads now decrypt from the encrypted disk cache instead
  of retaining image payloads in the worker's Python memory cache.
- Added admin-only cache status, encrypted-byte totals, RAM metadata count, and
  a confirmation-gated manual clear button. This is still encrypted per-file
  storage; it is not a QCOW2/LUKS image-backed cache.
- Logs use the normal document scroll, sticky log controls, and database-side
  search across retained records (up to 5,000 matching records per query).
- Admins can invoke the configured internal AI from a failed/incomplete log
  row and see its explanation in the UI. This is analysis-only; automatic code
  or setting mutation and provider retries are deliberately not performed.

## Diagnosis of square edit fallback

The planner previously marked every edit with missing width/height as “no
provider geometry,” even after it had classified the source image's aspect.
That left providers free to use their square default. The new branch forwards
the source ratio only and keeps provider dimension fields omitted.

The recent Trixie request samples also showed that some calls arrived with a
64x64 input, and another call explicitly included a square size. Those records
do not prove that a widescreen original reached the proxy. Logs also showed an
edit image-field mismatch (`image` submitted while the selected schema expected
`images`); that remains a separate provider-schema issue and is not described
as fixed by the aspect-only change.

## Validation boundary

The release includes offline tests for unspecified widescreen edits, encrypted
repeat-read behavior, log search and mobile scroll wiring. No paid image request
is made by the test suite. Verify with a known widescreen source and inspect the
request log's source dimensions and final provider payload before claiming an
end-to-end provider result.
