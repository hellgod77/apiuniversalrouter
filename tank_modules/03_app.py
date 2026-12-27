# =============================================================================
# FASTAPI
# =============================================================================
PROVIDER_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=PROVIDER_THREAD_WORKERS,
    thread_name_prefix="tank-provider",
)


RETENTION_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="tank-retention")


def retain_result_later(owner, request_id, plan, raw, response, status="complete"):
    def persist():
        try:
            tank_control_plane.retain_image_artifact(owner, request_id, plan, raw, response, status=status)
        except Exception:
            logger.exception("Retention failed; provider result remains valid request_id=%s", request_id)
    return RETENTION_EXECUTOR.submit(persist)


def apply_operational_settings():
    from operational_settings import ENV
    values = tank_dashboard.operational_settings()["values"]
    for key, env in ENV.items():
        if key not in values:
            continue
        os.environ[env] = str(values[key]).lower() if isinstance(values[key], bool) else str(values[key])
    globals().update(
        DEFAULT_PROVIDER_TIMEOUT_SECONDS=values["provider_timeout_seconds"],
        DEFAULT_PROVIDER_MAX_WAIT_SECONDS=values["provider_timeout_seconds"],
        DEFAULT_PROVIDER_POLL_INTERVAL_SECONDS=values["poll_interval_seconds"],
        RETURN_FORMAT_ORDER=([values["output_mode"]] if values["output_mode"] in {"webp","jpeg","png"} else values["return_format_order"].split(",")),
        CLIENT_IMAGE_RETURN_MODE=values["client_image_return_mode"],
        CLIENT_IMAGE_RETURN_ORDER=values["client_image_return_order"],
        RETURN_IMAGE_QUALITY=values["return_quality"],
        RETURN_WEBP_LOSSLESS=values["return_webp_lossless"],
        RETURN_WEBP_METHOD=values["return_webp_method"],
        RETURN_FORMAT_NORMALIZER_ENABLED=values["output_mode"] != "passthrough",
        IMAGE_MEMORY_CACHE_TTL_SECONDS=values["image_url_ttl_seconds"],
    )
    os.environ["TANK_PROVIDER_MAX_WAIT_SECONDS"] = str(values["provider_timeout_seconds"])


async def configure_thread_budgets():
    if os.environ.get("TANK_SDK_AUTO_UPDATE","1") == "1":
        subprocess.Popen([sys.executable,str(BASE_DIR / "sdk_refresh.py")],stdin=subprocess.DEVNULL)
    try:
        import anyio.to_thread

        limiter = anyio.to_thread.current_default_thread_limiter()
        limiter.total_tokens = ANYIO_THREAD_TOKENS
        logger.info(
            "Thread budget configured provider_workers=%s anyio_tokens=%s uvicorn_workers=%s",
            PROVIDER_THREAD_WORKERS,
            ANYIO_THREAD_TOKENS,
            UVICORN_WORKERS,
        )
    except Exception as exc:
        logger.warning("Could not configure AnyIO thread limiter: %s", exc)
    logger.info(
        "Return normalizer configured enabled=%s order=%s quality=%s webp_lossless=%s webp_method=%s",
        RETURN_FORMAT_NORMALIZER_ENABLED,
        RETURN_FORMAT_ORDER,
        RETURN_IMAGE_QUALITY,
        RETURN_WEBP_LOSSLESS,
        RETURN_WEBP_METHOD,
    )
    logger.info(
        "Locked image core loaded version=%s policy=pil_source_orientation_only,client_edge_absolute,provider_caps_retry_only",
        CORE_GEOMETRY_VERSION,
    )
    tank_dashboard.initialize(
        base_dir=BASE_DIR,
        core_version=CORE_VERSION,
        log_path=LOG_PATH,
        retention_days=int(os.environ.get("TANK_STRUCTURED_LOG_RETENTION_DAYS", "30")),
    )
    logger.info(
        "Dashboard database ready path=%s telemetry_writes=enabled profile_editor=%s",
        tank_dashboard.DB_PATH,
        "enabled" if tank_dashboard.DASHBOARD_ADMIN_KEY else "disabled (set TANK_DASHBOARD_ADMIN_KEY)",
    )
    apply_operational_settings()
    tank_control_plane.initialize(
        base_dir=BASE_DIR,
        core_version=CORE_VERSION,
        dashboard_version=DASHBOARD_VERSION,
        image_core_version=CORE_GEOMETRY_VERSION,
        dashboard=tank_dashboard,
        logger=logger,
        query_reference=QUERY_CONTROL_REFERENCE,
        reload_callback=reload_changed_provider_modules,
    )
    from embeddings_service import LocalEmbeddingService
    tank_control_plane.local_embeddings = LocalEmbeddingService(BASE_DIR, logger, state_dir=tank_control_plane.database.path.parent)
    tank_control_plane.router.local_embeddings = tank_control_plane.local_embeddings
    tank_control_plane.local_embeddings.native_localai=getattr(tank_control_plane,"localai",None)


@asynccontextmanager
async def tank_lifespan(fastapi_app: FastAPI):
    await configure_thread_budgets()
    tank_control_plane.localai.launch()
    audio = getattr(tank_control_plane, "local_audio", None)
    manager = getattr(tank_control_plane, "services", None)
    if audio and manager:
        try:
            if audio.values().get("enabled"):
                await asyncio.to_thread(manager.restore_running)
        except Exception as exc:
            logger.warning("Audio service recovery unavailable (%s). See Local inference.", type(exc).__name__)
    access = getattr(tank_control_plane, "model_access", None)
    # Model discovery and key grants both depend on the installed variants.
    if audio and manager:
        if audio.values().get("enabled") and any(s["slug"]=="local-whisper" and s["installed"] and
                         s["desired_state"]=="running" for s in tank_control_plane.database.local_services()):
            for attempt in range(16):
                audio.gateway._whisper_options=None
                if (await audio.gateway.whisper_options()).get("models"):
                    break
                await asyncio.sleep(.5)
    if access and access.pending():
        await asyncio.to_thread(access.migrate,tank_control_plane.router.assignable_catalog)
    async def purge_guard_media():
        while True:
            with tank_control_plane.database.connect() as connection:
                connection.execute("DELETE FROM paid_image_results WHERE created<=?",(time.time()-600,))
            try:
                await asyncio.to_thread(tank_control_plane.delivered.purge)
            except Exception:
                logger.warning("Delivered result cleanup deferred")
            await asyncio.sleep(60)
    purge_task=asyncio.create_task(purge_guard_media())
    try:
        yield
    finally:
        purge_task.cancel()
        await asyncio.gather(purge_task,return_exceptions=True)
    audio=getattr(tank_control_plane,"local_audio",None)
    if audio:
        audio.close()  # Bounded shutdown; the provider executor may already be closed.


app = FastAPI(title="Tank v17 LocalAI Model Router", version=VERSION, lifespan=tank_lifespan)
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=os.getenv("TANK_TRUSTED_PROXY_CIDRS","127.0.0.1,::1").split(","))
from delivery_audit import DeliveryAuditMiddleware


