# Deployment notes

Trixie experimental service, port 8766. Install this source in `/opt/4my-model-router-v15.6.3-r5.10-edge-voice-discovery` and use the `70-r5.10-edge-voice-discovery.conf` systemd drop-in. Rollback: point ExecStart back to `/opt/4my-model-router-v15.6.3-r5.9-log-center/image.py`. Production port 7555 is not changed.
