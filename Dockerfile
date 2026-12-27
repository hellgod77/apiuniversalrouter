FROM python:3.11-slim
WORKDIR /opt/tank
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg openssl && pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=8766 TANK_CONTROL_DB=/data/control.sqlite3 TANK_ENCRYPTION_KEY_FILE=/data/tank.key TANK_STRUCTURED_LOG_DB=/data/dashboard.sqlite3 TANK_IMAGE_URL_CACHE_DIR=/data/media TANK_LOCAL_AUDIO_DATA_ROOT=/data/audio TANK_LOCAL_SERVICE_RUNTIME_ROOT=/data/services TANK_LOCAL_AUDIO_SHARED_RUNTIME=/data/audio-runtime PYTHONDONTWRITEBYTECODE=1
VOLUME ["/data"]
EXPOSE 8766
CMD ["python","image.py"]
