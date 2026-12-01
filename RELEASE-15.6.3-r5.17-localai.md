# 15.6.3-r5.20.1

- Restored AudioGateway.models(), accidentally removed in r5.16; fixes the audio catalog HTTP 500 and restores Edge TTS/Whisper discovery.
- Added administrator LocalAI runtime install, uninstall (retains models), start/stop and boot controls. Runs with its web UI disabled on loopback, with a generated internal credential.
- Added server background jobs and task-bar progress/log polling, explicit gallery-model installation, installed-model selection and registration in Tank model profiles.
- Added a managed-process dialog with administrator stop controls; existing audio services use their existing controls.
- Kept public Tank service on port 8766, existing database and credentials. LocalAI uses an available internal port.
- LocalAI 4.12.1 is downloaded on install; the clean ZIP contains all Tank code and installer, excludes runtime binaries/models and secrets.
- No local inference model is downloaded automatically. Existing speech engines remain separate until explicitly replaced by a compatible LocalAI model.
