# 4My Model Router v15.55.1 — media routes and delivery

Version: 15.55.1

- Normalizes repeated path separators before route matching, so clients that accidentally request `/v1//audio/voices` reach the same voice catalog as `/v1/audio/voices`.
- Keeps MIME-aware image names and the dual/optional-quad response behavior from v15.55.0.
- Retained image links remain repeatable until their configured expiry; successful reads do not delete media.
- Manual ZIP excludes databases, credentials, and runtime state.
