# Model Router R25 edit1 – GitHub distribution

This GitHub branch contains the December 27, 2026 signed R25 edit1 application. The 222 signed payload files, release manifest and signature are unchanged from the supplied ZIP. Packaging files are separate, and do not become part of the signed native installation archive.

## Native/base install (Linux systemd)

Download **4my-model-router-15.6.3-r5.20.25-edit1.zip** from the release. It extracts directly into the destination with no outer directory. From a clean directory, extract install.sh from the archive and run:

```sh
unzip -j 4my-model-router-15.6.3-r5.20.25-edit1.zip install.sh
sudo bash install.sh --archive 4my-model-router-15.6.3-r5.20.25-edit1.zip --port 18765 --install-dir /opt/4my-model-router-15.6.3-r5.20.25-edit1 --service 4my-model-router-r25-edit1
```

Use a clean, separate service and data directory. The signed updater compares numeric revisions; do not use it to replace another R25 build with the same numeric version. Back up the current database and matching encryption key before any later migration. For a Git checkout, the branch has the same source; build the signed base ZIP with the helper below rather than using GitHub's automatic source ZIP, which adds a directory prefix.

## Docker / Portainer

In Portainer on a standalone Docker endpoint, select **Stacks → Add stack → Repository**:

- Repository URL: `https://github.com/hellgod77/apiuniversalrouter.git`
- Repository reference: `refs/tags/r5.20.25-edit1` (or the branch `refs/heads/r25-edit1` while testing)
- Compose path: `portainer-git.yaml`
- Stack variables: `TANK_ADMIN_USERNAME=admin`, `TANK_ADMIN_PASSWORD=<strong private password>`, `ROUTER_HOST_PORT=18765`.
- The default application listeners are IPv4 `0.0.0.0` and IPv6 `::`; an empty `ROUTER_BIND_IP` publishes the port on all host interfaces (actual IPv6 routing depends on Docker networking). Set `ROUTER_BIND_IP`, `TANK_BIND_IPV4`, and `TANK_BIND_IPV6` as needed. Use a firewall or private reverse proxy; do not expose first-run browser setup to the internet. Set `TANK_BASE_PATH` / `TANK_PUBLIC_BASE_PATH` for subpath deployments and `TANK_TRUSTED_PROXY_CIDRS` to the precise proxy network. Do not trust arbitrary forwarding headers.

Alternatively download the Linux AMD64 image TAR.GZ from the versioned release, use **Images → Import**, then upload or paste **portainer.yaml** under Stacks. The persistent named volume mounts at `/data` and holds the database, encryption key, retained uploads/media, custom providers, and runtime state. The container refreshes only managed application files; never delete the volume during updates. Keep a consistent database and encryption-key backup. If no first-start password is supplied, the original first-admin browser setup remains available; `ROUTER_REQUIRE_ADMIN=1` disables that fallback until an admin exists. Environment credentials only bootstrap a new database, not reset existing accounts. Set `ROUTER_STARTUP_DIR` to a suitable directory if using the optional startup seed/app overlay. Never put secrets in Git.

For Git on a local Docker host, clone the version-specific tag, copy `stack.env.example` to `stack.env`, set an admin password, and run `docker compose -f portainer-git.yaml up --build -d --wait`. Additional `TANK_*` settings go in stack.env. Keep port 18765 separate from the older test build (18766) and production (8766). Turn off automatic updates for this tagged install. For optional NVIDIA passthrough, use `portainer-git-gpu.yaml` for Git builds or `portainer-gpu.yaml` for the imported image; use a supported NVIDIA Linux driver, NVIDIA Container Toolkit and a GPU-capable engine. Device exposure is not itself CUDA acceleration: local Whisper/TTS may need compatible runtime libraries and engine setup. The Tesla P40 is not tested here. Host systemd-managed GPU/audio services are not guaranteed in Docker; connect external LocalAI/Whisper or other GPU inference services as needed.

## Rebuild the exact signed base payload from Git

```sh
python3 release-tools/package_base.py dist
```

The helper verifies the cryptographic signature and all 222 payload hashes before writing the flat archive. Neither the old main branch nor the Docker test branch was changed.
