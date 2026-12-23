# 4My Model Router 15.6.3-r5.20.26

This Docker test packages the r5.20.25 dashboard, model builder, per-user keys, provider routing and Playground. It runs one router process on port 8766 inside the container. Use a fresh stack and volume for testing. The default host port is 18766 so your live router can stay on 8766.

## Fastest test with Portainer

Use a Linux x86-64 Docker Standalone endpoint. Keep port 18766 behind a LAN or VPN firewall. The Portainer stack publishes on all host interfaces by default. Set ROUTER_BIND_IP to a specific address on your Docker host to narrow access. Use HTTPS through your reverse proxy before allowing remote users.

1. In the endpoint's **Images → Import**, upload the supplied linux-amd64.tar.gz as-is. Verify the image tag is **4my-model-router:15.6.3-r5.20.26**. If your proxy limits uploads, copy the archive to the Docker host and run `docker load -i 4my-model-router-15.6.3-r5.20.26-linux-amd64.tar.gz` instead.
2. On that same endpoint, choose **Stacks → Add stack → Upload**. Name it **router-test** and upload **portainer.yaml**. Keep forced image pulls off. No registry login is required.
3. Under environment variables, add **TANK_ADMIN_PASSWORD** with a unique long password. A password of at least eight characters is required for a new stack. Optional **TANK_ADMIN_USERNAME** defaults to **admin**. If port 18766 is occupied, add **ROUTER_HOST_PORT** with a free host port. Leave **PORT** at 8766.
4. Deploy the stack. Wait for Healthy, then visit `http://YOUR-DOCKER-HOST:18766/` and sign in. Check `/health` for the version. Once login succeeds, remove the password variable and redeploy with the same stack name and volume. Changing the variable later does not reset an existing account.
5. Add an existing provider and its credential in the dashboard. Link a model, grant access to a router key and use the Playground with that key. Provider calls can incur costs. This package contains no accounts, provider keys or models.

If startup fails, open the router container logs. Check the image tag, available host port, password and volume permissions. Stack environment values can be visible to Docker administrators. For a file-based password use TANK_ADMIN_PASSWORD_FILE=/startup/admin-password and provide a readable file instead of setting TANK_ADMIN_PASSWORD.

## Build from private GitHub instead

Choose **Stacks → Add stack → Repository** on a Docker Standalone endpoint with Compose build support. Enable authentication with a GitHub username and read-only repository token in Portainer's Git fields. Keep that token out of the stack variables.

| Portainer field | Value |
| --- | --- |
| Repository URL | https://github.com/hellgod77/endpointproxy.git |
| Repository reference | refs/heads/docker-test-r5.20.26 |
| Compose path | portainer-git.yaml |

Use the same admin variable and private networking as above. The first build needs internet access to Docker Hub and PyPI. Leave automatic updates off during testing. Use the import method if your Portainer installation cannot build images from Git. Use one deployment method at a time. For a fork, change the URL and reference accordingly.

Each successful Docker smoke test on the test branch also saves a private router-portainer-linux-amd64 artifact for seven days. Extract the outer ZIP in place to get the stack file and compressed image. Leave the image compressed.

## Local checkout or flat ZIP

Extract the source ZIP directly into the selected directory. With Docker Desktop in Linux container mode or Docker Engine and Compose v2.24+ installed, optionally copy .env.example to .env, set TANK_ADMIN_PASSWORD and run `docker compose up --build -d --wait`. On Windows you can run Start-Router.cmd. Open http://127.0.0.1:18766 on that computer. If using the local browser setup without a password, create the first administrator in the browser while bound to loopback. Stop with `docker compose down` or Stop-Router.cmd. Keep the named volume.

## Settings, startup files and existing data

- Portainer supplies stack.env from its environment fields. Local Compose reads .env. Standard TANK_* settings pass through. See .env.example. Translate any old host file paths to their container locations. For a proxy subpath, set TANK_BASE_PATH=/router and use /router/ in the browser.
- For optional startup files, set ROUTER_STARTUP_DIR in Portainer to an existing absolute directory on the **Docker host**. Local Compose uses ./startup. The mount is read-only at /startup. Allow UID 10001 to read the files and traverse the directories. Use regular files and no symlinks.
- For a fresh deployment, leave seed empty. To test a migration, stop writes and back up the original first. Put a consistent offline copy of tank.v15.control.sqlite3 and its matching tank.v15.encryption.key in **seed/** before the first start. Include the original key through TANK_ENCRYPTION_KEY instead if that was how the database was created. Include image.v15.dashboard.sqlite3 if you need old reporting. Seed files copy once into an empty deployment. Use your existing login for a restored database. Never share the live database or volume between instances.
- **app/** overlays files under /data/router on every start. For example app/providers/custom/example.py supplies a custom provider. Only load trusted code. Removing an overlay and restarting restores a packaged file or removes the managed override. Back up UI edits before replacing files.
- The stack's router-data volume holds /data, including account data, key, logs, cache, custom modules and the runtime copy. The first environment-created admin's router key is at /data/router/tank.v15.initial-admin.txt. Secure the full volume. Stop the stack before taking a consistent backup. Keep the stack name stable. Never use down -v on a deployment you want to keep.
- To roll back, stop the test stack and select the previous image and a copy of its pre-upgrade volume. Rebuild or replace the image to update. The Linux systemd updater is for native installs.
- LocalAI, GPU inference, browser automation and host-managed services remain external. Point providers at reachable endpoints. For an engine on the Docker host use host.docker.internal and its port, with a listener and firewall that accept Docker traffic. Inside the container localhost is the router itself.
- This is a private test build. Anyone with the source ZIP, repository access or the Docker image can inspect the Python and web code. There is no licensing server or watermark.
