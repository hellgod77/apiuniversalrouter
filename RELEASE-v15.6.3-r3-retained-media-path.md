# 15.6.3-r3-retained-media-path

Target: Trixie 15.6.3 service on port 8766.

## Fix

Retained images were stored beneath the application code directory. Replacing
that directory removed image files while leaving their encrypted metadata in
the database. Retained files now live beside the control database in persistent
application data. Startup copies any legacy retained files without deleting
the originals.

The four images recoverable from the r2 rollback snapshot are restored to the
persistent media directory, so their existing log entries can display them.
The main UI header now visibly reports 15.6.3-r3.

## Verification

- Python and JavaScript compile checks: passed.
- Retained-media migration regression test: passed.
- Focused control-plane, media-log, and return-image suite: 33 passed.
- Base r2 full suite: 203 passed.

## Rollback

The existing r2 rollback snapshot is preserved. The r3 deployment creates a
separate snapshot before replacement.
