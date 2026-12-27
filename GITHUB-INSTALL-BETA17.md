# Model Router 17.0.0-beta.3 · test prerelease

The 220 payload hashes in the supplied flat native archive match its manifest. All 221 base members remain byte-for-byte unchanged. No release signature was supplied; this is a manifest-verified **unsigned beta**. Do not upgrade production or reuse its data volume.

## Native Linux / Git installation

Download the version-specific flat application ZIP (not GitHub's generated Source code ZIP), or generate it from a checkout of the beta tag:

```sh
python3 release-tools/package_base.py dist
```

Extract the ZIP directly into a clean staging directory. On a Debian/Ubuntu or RHEL-family machine with systemd, Python 3.11+, venv, unzip and curl, review the supplied installer before running:

```sh
sudo bash install.sh --archive 4my-model-router-17.0.0-beta.3.zip --port 8767 --install-dir /opt/4my-model-router-17.0.0-beta.3 --service 4my-model-router-17.0.0-beta.3
```

This uses separate native application and runtime directories. The beta has its own browser-first administrator setup; the app also accepts TANK_ADMIN_USERNAME / TANK_ADMIN_PASSWORD / TANK_ADMIN_DISPLAY_NAME at process startup. The native installer starts its systemd service immediately, so use the browser setup on an isolated host, or configure those values in a protected systemd EnvironmentFile and start the new service with it after preparing a safe first-start deployment. Native defaults bind IPv4 0.0.0.0 and IPv6 ::; override TANK_BIND_IPV4 or TANK_BIND_IPV6 in the service environment (empty disables that family). PORT controls the listener. Mount paths and trusted proxy CIDRs can also be set via the environment.

## Docker / Portainer

Select **Stacks → Add stack → Repository** (Docker Standalone):

- Repo: https://github.com/hellgod77/apiuniversalrouter.git
- Ref: `refs/tags/17.0.0-beta.3` after successful release (or the beta branch `refs/heads/v17.0.0-beta.3` while testing).
- Compose path: `portainer-git.yaml`.
- Optional first-start Stack variables: TANK_ADMIN_USERNAME, TANK_ADMIN_PASSWORD, TANK_ADMIN_DISPLAY_NAME. If not supplied, complete first-start setup in the browser **before exposing any public or shared port**. To require a preconfigured administrator, also set ROUTER_REQUIRE_ADMIN=1. Password variables work only when the DB has no users. A startup password file can be mounted under /startup and set with TANK_ADMIN_PASSWORD_FILE instead.
- Host port defaults to 18767 and internal port to 8767. All host interfaces are published by default (dual-stack where the Docker host supports it); set ROUTER_BIND_PREFIX to `127.0.0.1:` or a private-IP prefix to restrict access. Set TANK_BIND_IPV4 or TANK_BIND_IPV6 in stack.env to override app bind addresses; an explicitly empty value disables that address family.
- For reverse proxies, set TANK_BASE_PATH and TANK_PUBLIC_BASE_PATH (if mounting below root), TANK_TRUSTED_PROXY_CIDRS to your specific trusted proxy subnet, and TANK_COOKIE_SECURE appropriately. Never trust arbitrary public forwarded headers.

For a prebuilt image, import the versioned Linux AMD64 TAR.GZ in Portainer Images, then upload/paste portainer.yaml under Stacks. For local CLI Docker use:

```sh
cp stack.env.example stack.env
# Fill in environment values, if desired
docker compose --env-file stack.env -f portainer-git.yaml up --build -d --wait
```

Database, encryption key, retained media, uploads, audio runtime, persistent provider files, logs and startup state stay in the named `router-data` volume. Container entrypoint refreshes packaged code in /data/router without deleting untracked runtime files. Optional /startup seed and app overlays are read-only bind mounts, and seed data is applied only upon initial creation. Back up the entire mounted volume, including its matching encryption key. Do not use `down -v` or change the Compose project name when recreating an existing instance.

## NVIDIA GPU and beta LocalAI limitations

Use the optional compose.gpu.yaml override on a host with a compatible NVIDIA driver and NVIDIA Container Toolkit:

```sh
docker compose --env-file stack.env -f portainer-git.yaml -f compose.gpu.yaml up --build -d --wait
```

This grants NVIDIA device visibility; GPU inference libraries/models must still support the selected GPU and be configured. No physical GPU has been tested by the packaging smoke test. **17 beta relies on a managed LocalAI process installed through native systemd**; this static image intentionally bars host systemd control and sets TANK_LOCALAI_BOOTSTRAP=0. Consequently, its native LocalAI-managed cloud routing and local inference features may require the native installation or a separately configured compatible endpoint. Do not mount the host Docker socket or grant privileged mode to work around this. The base archive is unchanged so its native LocalAI controls remain available on a suitable test host.

Updates for this Docker build use versioned images/tags, not the native systemd updater. This beta release must never change the stable latest release/tag.
