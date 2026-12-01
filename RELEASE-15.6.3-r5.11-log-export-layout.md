# 4My Model Router 15.6.3-r5.11-log-export-layout

- Removed the nested scroll box from request logs; cards reflow before content can exceed the panel width.
- Added media download links and a full stored-trace JSON export beside AI review.
- Added selected-account artifact metadata to administrator exports.
- Admin exports contain data retained in the log database; values redacted before storage cannot be restored.

Deployed on Trixie port 8766 only. No database migration. Port 7555 remains untouched.
