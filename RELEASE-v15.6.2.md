# 4My Model Router v15.6.2
Build tag: clean-state-taskbar-api-alias-r2
Target: Trixie experimental service on port 8766.

- Starts with an empty per-instance database and newly generated encryption key; create the first admin account on first visit.
- Leaves v15.55/7555 and all previous instance data untouched.
- Canonicalizes /api/v1 to /v1, including mounted paths and provider slugs.
- Shares the existing system local-audio/service runtime paths while keeping account settings, voice references, logs, and control database separate.
- Only refreshes logs while the Logs page is open; stable SSE updates avoid repeated identical events.
- Adds a persistent task indicator and visible save feedback.
- Fixes the Local audio heading layout and removes the redundant private-engine credential editor.

Validation is described in the deployment report; provider credentials and model profiles are intentionally not migrated into this clean instance.

Revision 2 adds network-failure task completion and cache-busts the final UI assets.
