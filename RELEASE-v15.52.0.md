# 4My Model Router v15.52.0 — Trixie sidebar UI

This Trixie-only release restores the blue-gray control-room palette and moves primary navigation into a collapsible left sidebar. The header remains fixed while the page scrolls, the sidebar toggle remains reachable on desktop and mobile, and mobile navigation opens as a dismissible drawer. The existing Agents & diagnostics console is available as an in-console page under the same header and sidebar; its authenticated behavior is unchanged.

The existing page IDs, access visibility rules, and navigation handlers are preserved. Sign-in and sign-out controls now live at the bottom of the sidebar; theme and help controls remain in the header. The existing endpoint guide continues to provide Images, Audio, Text, Direct, and Cloud proxy sections.

No API host deployment, provider routing behavior, image geometry, IMB format, or prompt rewriting behavior is changed in this release.

Validation: JavaScript syntax, JSON metadata, HTML structure, navigation controls, and responsive layout should be checked before deployment. The Trixie service and public `rtr.4my.us` route are health-checked after replacement.
