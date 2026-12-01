# 4My Model Router Proxy v15.40-playground-route-cache-fix

v15.39 added the combined learned-route, local-audio, saved-model, and local
embedding Playground picker. This follow-up changes every browser asset cache
identifier and the document title so a client cannot continue using a stale
v15.37 Playground script after the server update. The visible header, browser
title, health response, core, dashboard, and control-plane now all report the
same v15.40 tag.
