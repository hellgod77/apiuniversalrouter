# 4My Model Router 15.6.1

This maintenance revision fixes false-positive image-generation blocks after a
completed edit. The prior default held a five-minute guard keyed only by
provider, provider API-key fingerprint, and model family. A later generation
using those same broad identifiers could be rejected even when it was a new
request and the edit had failed.

The completed-edit guard is now disabled by default. Operators may explicitly
opt in with `TANK_EDIT_GENERATION_GUARD_SECONDS` if their workflow requires it.
Protection against a genuinely simultaneous ambiguous edit/generation remains
active. The router does not reuse another request's output.

## Validation

- Regression tests cover a new generation after a failed edit.
- Existing opt-in completed-request guard behavior remains tested.
- In-flight duplicate protection remains tested.
- No billable provider inference is used for release testing.
