# Deploy 15.6.3-r5.9-log-center on Trixie

Target: the isolated v15.6.3 service on port 8766. The v15.55.2 service on 7555 is independent and must remain untouched.

The release uses the existing control database, dashboard database, encryption key, audio runtime and raw-capture path under /var/lib/4my-model-router-v15.6.3. No database migration is required.

The installed systemd unit points to /opt/4my-model-router-v15.6.3-r5.9-log-center/image.py. To roll back, restore the prior unit ExecStart target /opt/4my-model-router-v15.6.3-r5.8-cloud-model-router/image.py, reload systemd, and restart only 4my-model-router-v15.6.3.service. Existing r5.8 source and ZIP remain available.
