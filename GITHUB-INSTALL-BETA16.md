# 16.0.0-beta.1 | isolated vector preview

**Pre-release, not a production recommendation.** This is the December 27 supplied beta source with all 220 SHA-256 manifest entries unchanged. The original ZIP has a manifest but no detached signature. It is a separate experiment, not an upgrade of R25 or a replacement for the latest stable release.

## Base / native install

Download the flat application ZIP from the release. Extract into the chosen directory and run `sudo bash install.sh` as in RELEASE-16.0.0-beta.1.md (Debian 13 or Ubuntu 24.04 WSL2, apt and pgvector availability). Start with `sudo tank16 start`. The original native beta uses fixed paths and loopback port 8768; no native installer changes were made. Follow its release notes for WSL-specific behavior and private vector storage. Do not import R25's data.

## Docker / Portainer

Choose a new stack name, for example tank16-beta1, and a private Docker host. Use the public repo URL `https://github.com/hellgod77/apiuniversalrouter.git`, select Git branch `refs/heads/v16.0.0-beta.1` (or the exact release tag), and use Compose path `portainer-git.yaml`. Alternatively import the tested dual-image TAR.GZ from this release and deploy `portainer.yaml`. For a local Git checkout, create `stack.env` from `stack.env.example` and run:

```sh
docker compose --env-file stack.env -f portainer-git.yaml up --build -d --wait
```

Supply two strong, different stack variables: TANK16_POSTGRES_PASSWORD and TANK16_DB_PASSWORD. Keep them secret and keep the same values after initial creation; PostgreSQL initialization scripts only run on an empty vector volume. A separate Open WebUI role/database is optional on first initialization using TANK16_WEBUI_DB_PASSWORD. Do not replace Open WebUI's primary DATABASE_URL. PostgreSQL is isolated on the internal Compose network and not host-published. Connect Open WebUI only via a deliberately shared private network or tunnel.

The router starts on container port 8768 and host port 18768 by default to coexist with other builds. PORT and ROUTER_HOST_PORT override these. The application defaults to both IPv4 and IPv6 listeners (TANK_BIND_IPV4=0.0.0.0 and TANK_BIND_IPV6=::; empty disables that family), and the access network enables IPv6. Host DNS, firewalls, Docker and reverse proxy configuration still control IPv6 reachability. The router is published to host interfaces; **restrict access at the firewall/reverse proxy before deployment**. For reverse proxies set TANK_BASE_PATH/TANK_PUBLIC_BASE_PATH, and set TANK_TRUSTED_PROXY_CIDRS to just the actual trusted proxy's IP/range; do not trust arbitrary forwarding headers.

First-run browser setup is retained: leave TANK_ADMIN_PASSWORD blank to create your admin on the setup page from a private network. Alternatively provide TANK_ADMIN_USERNAME and TANK_ADMIN_PASSWORD (or TANK_ADMIN_PASSWORD_FILE mounted under /startup) to initialize on first boot. Existing accounts are not overwritten. Do not expose an uninitialized router publicly.

Named volumes: router-data holds DB, key, application runtime, retained uploads/media, embeddings cache, logs and custom files; vector-data holds PostgreSQL data. /startup is read-only and optional; /startup/seed seeds only a fresh router data directory, and /startup/app can overlay explicitly trusted application files. On image replacement, packaged application files are refreshed but runtime data is retained. Perform stopped-stack backups of both volumes and encryption key, and retain prior image tags; never remove volumes to update.

The optional portainer-gpu.yaml Compose override exposes NVIDIA GPU devices if the host supports NVIDIA Container Toolkit. Example:

```sh
docker compose --env-file stack.env -f portainer-git.yaml -f portainer-gpu.yaml up --build -d
```

This packaging does not install CUDA, guarantee GPU use by CPU MiniLM/FastEmbed, or run host-systemd-managed services inside the container. Select a compatible GPU-enabled inference service externally if needed. GPU/device access must be tested on the actual host. Do not mount the Docker socket or use privileged mode.

The first local MiniLM load may need internet access and time. The test workflow checks image build/import, startup health, vector extension and similarity with a private temporary database, and data persistence; model downloads, live providers and host GPU are not claimed to be verified.
