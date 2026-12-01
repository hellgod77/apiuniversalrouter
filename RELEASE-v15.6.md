# 4My Model Router 15.6

The 15.6 release keeps the 15.x router and interface as its base. The visible
version is intentionally short: `15.6`.

## Included in this build

- Compact three-theme selector: blue-gray, dark, and light.
- Logs use one contained scrolling list with a persistent toolbar, filters,
  search, refresh, and top/bottom navigation.
- Log privacy and retained-media preferences live with account settings rather
  than inside Logs.
- Retained image, audio, and video files can be downloaded from their request
  entry. Images enlarge on hover and open in the existing media viewer; audio
  and video expose native controls and attempt hover playback on desktop.
- Common audio/video MIME types are served through the authenticated retained
  media endpoint.
- Agent documentation now states what the current MCP can safely change and
  how core releases must be staged, tested, recorded, and rolled back.

## Not represented as complete

This build does not yet replace the SQLite control-plane database with a
shared MySQL/MariaDB backend, provide a database migration wizard, or include
clustered media storage. The current internal AI/MCP cannot patch and activate
core Python code by itself; the documented boundary is deliberately explicit.
Those functions require further implementation and tests before they can be
called available. Existing Playground/model profile behavior is retained.

## Validation

Release validation is performed on the Trixie host before activation. No
billable provider inference is part of the release smoke test.
