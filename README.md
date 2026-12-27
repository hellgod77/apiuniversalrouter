# Tank Model Router 15.6.3-r5.20.25 · edit1

## Hosting

For DreamHost, extract the hosting ZIP into the document root of https://rtr.4my.pro/ and leave the application ZIP intact. Serve index.json, install.sh, install.ps1, objects/ and the versioned ZIP as static files. Disable directory listings. Upload the ZIP and objects before replacing the index and installers. No PHP or database is needed on the mirror. Never upload an installation directory, local settings, databases, a signing key or server keys.

## Fresh Linux installation

Use a clean Debian/Ubuntu or RHEL-family system with systemd, Python 3.11 or later, venv, curl, unzip and OpenSSL. Run the following after publishing the release. Review scripts before running them with elevated privileges.

    curl -fsSL https://rtr.4my.pro/install.sh | sudo bash

From PowerShell targeting a Linux server over SSH, with SSH and SCP available

    irm https://rtr.4my.pro/install.ps1 | iex

The PowerShell installer prompts for the Linux destination. Use an account with root privileges or passwordless sudo. The default port is 8766. Keep it private until the first administrator has been configured. The application ZIP also works directly after extracting it and running the bundled install.sh with --archive and the path to the original application ZIP. Dependencies download at install time.

## Upgrading an existing managed Linux installation

For a first upgrade from r20 or r24, replace UNIT.service with the actual service name. Use the same host and service. Do not install over an existing directory or start two versions on one database.

    curl -fsSL https://rtr.4my.pro/install.sh | sudo bash -s -- --upgrade UNIT.service

Offline, extract the new application ZIP into a separate folder, then run its bundle_update.py using the existing installation's virtual environment.

    sudo /opt/OLD/.venv/bin/python /path/to/new/bundle_update.py --upgrade /path/to/application.zip UNIT.service

For future versions use Admin → Install a signed update. Pick the application ZIP, supply an HTTPS ZIP link or leave both blank for the default mirror. Preview the file changes and confirm. An update checks the signed manifest, version, hashes and old installation, stages a sibling directory and reuses unchanged files. Locally edited installations, incompatible dependencies and nonstandard layouts require manual review. The operator must keep the previous directory for the virtual environment. The updater requires persistent TANK_CONTROL_DB, a dedicated /opt installation, a working directory and systemd. It stops the service for the control database snapshot and switch. Failed health checks restore the old unit and database. See Admin and the updates/status.json file next to the control database. The snapshot contains private account data. Keep the updates folder private. Check service logs after a failed upgrade. Inspect any abandoned staging directory and backup before retrying.

## Mapping and access

Select a connection and a model, review suggested tasks, then choose Map this model. Other capabilities allows manual choices when the provider omits a task. Each checked task can use its own provider and model. Choose Image editing and Send it to the selected Image editing endpoint to route image-bearing generation calls there. A manually assigned capability remains unverified until you test inference. Saving makes read-only checks. Open Playground for paid tests.

Set an optional shortcut in the task, for example studio-edit, to use POST /api/r/studio-edit with the same Tank key. Provider paths are relative to the selected connection. A custom provider path uses the generic relay, so leave it blank for native provider adapters. Background jobs can use a poll path such as /jobs/{id}. A provider with a custom authentication or result format may require an adapter.

Select Grant access to API keys while saving. Use Workspace → API keys for removals and group access. Admins publish shared aliases. Older implicit catalog grants are retired. Check assignments after upgrading, especially keys previously relying on automatic access. Repeated API and MCP calls are grouped in Admin → Audit. The optional reduced logging policy keeps the last ten HTTP 200 records for each account and path within seven days, plus problem records. This policy is independent of detailed inference logs. Enabled retained images expire after 30 days for users. New admin-retained images last until cleared. Workspace → Overview can erase retained images or provider credentials for the signed-in account.

For a clean container build use the extracted release as the context. Docker uses an allowlist. Keep /data private and persistent across container replacements. Use image replacement for containers. The in-app launcher is for systemd. Do not export a container with mounted state or commit a running container to publish a build.

To move hosting, set TANK_RELEASE_ORIGIN for the Bash installer or $env:TANK_RELEASE_ORIGIN for PowerShell. Use a direct HTTPS link in Admin for an alternate ZIP. The default host is rtr.4my.pro. No licensing or profile information is transmitted.

Administrators can start a logged route repair from the editor when an internal assistant is configured. The editor keeps up to ten previous mappings per model. Restore previous mapping returns to the preceding bindings, policy and shortcuts while retaining the current name and key assignments. This is separate from a service rollback. Check the actual inference result before relying on a model that the provider did not identify.

## Attachment handling in r25 edit1

The generation endpoint selects editing by default when a source arrives. A new mapping with both tasks starts in edit-on-attachment mode. Existing explicit choices remain in effect. A missing client attachment cannot be retrieved by guessing from previous requests. Use Require a source image to reject text-only calls for a reconstruction model. A file ID without an accessible image is rejected before submission. The upgrade package is for r24 and earlier managed 15 builds. For an existing initial r25 installation, stage separately and use the operator upgrade instructions for a later numbered release.
