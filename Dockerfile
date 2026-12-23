FROM python:3.12-slim-trixie
LABEL org.opencontainers.image.title="4My Model Router" org.opencontainers.image.version="15.6.3-r5.20.26"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/data/home PORT=8766 \
    TANK_AUTO_INSTALL=0 TANK_PIP_SYNC=0 TANK_SDK_AUTO_UPDATE=0 TANK_USE_VENV=0 \
    TANK_BIND_IPV4=0.0.0.0 TANK_BIND_IPV6="" TANK_UVICORN_WORKERS=1 \
    TANK_RAW_V1_CAPTURE=0 TANK_UNREDACTED_CAPTURE=0 TANK_CONTAINER=1
WORKDIR /opt/router
COPY requirements.txt ./
COPY docker/requirements.txt docker/requirements.txt
RUN python -m pip install --no-cache-dir --target /opt/packages -r docker/requirements.txt \
 && mkdir -p /data /startup && touch /data/.router-volume && chown -R 10001:10001 /data
ENV PYTHONPATH=/opt/packages PATH=/opt/packages/bin:${PATH}
COPY . .
RUN python -c "import fastapi, requests, wavespeed, openai, replicate, psycopg, onnxruntime, fastembed, sqlalchemy, imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8766
HEALTHCHECK --interval=20s --timeout=5s --start-period=60s --retries=3 CMD ["python","/opt/router/docker/health.py"]
ENTRYPOINT ["python","/opt/router/docker/entrypoint.py"]
