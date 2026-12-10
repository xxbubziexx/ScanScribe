"""Main FastAPI application."""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from . import __version__
from .config import get_settings, init_directories
from .database import SessionLocal, init_db
from .models.user import User
from .bootstrap_admin import ensure_default_admin
from .utils.limiter import limiter
from .routes import auth_router, settings_router, logs_router, maintenance_router, watcher_router, upload_router, users_router, transcriptions_router, chat_router, notifications_router, onboarding_router
from .routes.onboarding import is_onboarding_pending
from .routes.insights import router as insights_router
from .routes.events import router as events_router

from .services.http_client import close_async_client
from .services.task_manager import task_manager
from .services.update_notifier import notifier_service
from .services.watcher import get_watcher_service
from .services.queue_processor import get_processor
from .services.summaries_auto import start_auto_summary_worker, stop_auto_summary_worker
from .services.events_worker import (
    ensure_ner_model_loaded,
    is_events_pipeline_active,
    start_event_cleanup_worker,
    warn_if_no_monitors_configured,
)
from .logging_config import setup_logging

# Configure logging with custom handlers
setup_logging(app_name="scanscribe", level="INFO")
logger = logging.getLogger(__name__)

# Initialize settings and directories
settings = get_settings()
init_directories()

# Get service instances
watcher_service = get_watcher_service()
queue_processor = get_processor()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: startup and shutdown logic."""
    from .logging_config import WebSocketHandler

    try:
        loop = asyncio.get_running_loop()
        WebSocketHandler.set_main_loop(loop)

        init_db()
        logger.info("✅ Database initialized")
        ensure_default_admin()
        logger.info("✅ Directories initialized")
        logger.info(f"📁 Ingest: {settings.ingest_dir}")
        logger.info(f"📁 Output: {settings.output_dir}")
        logger.info(f"📁 Logs: {settings.log_dir}")

        pending_onboarding = False
        try:
            _ob_db = SessionLocal()
            try:
                pending_onboarding = is_onboarding_pending(_ob_db)
            finally:
                _ob_db.close()
        except SQLAlchemyError as ob_err:
            logger.warning("Could not check onboarding state on startup: %s", ob_err)

        if pending_onboarding:
            logger.info(
                "First-run onboarding pending — deferring Whisper/NER model loading and file watcher until setup completes at /app/onboarding."
            )
            start_event_cleanup_worker()
            logger.info("✅ Events cleanup worker started")
        else:
            await queue_processor.start()
            logger.info("✅ Queue processor started")

            pipe_cfg = getattr(settings.config, "events_pipeline", None)
            events_active = is_events_pipeline_active(pipe_cfg)
            ner_only = bool(getattr(pipe_cfg, "ner_only", False)) if pipe_cfg else False
            mode_label = "NER-only mode" if ner_only else "events pipeline"
            if ensure_ner_model_loaded():
                logger.info("✅ NER model loaded for %s", mode_label)
            elif events_active:
                logger.warning(
                    "⚠️ %s enabled but NER model failed to load",
                    "NER-only mode" if ner_only else "Events pipeline",
                )
            start_event_cleanup_worker()
            logger.info("✅ Events cleanup worker started")

            if events_active:
                warn_if_no_monitors_configured()

            await watcher_service.start()
            logger.info("✅ File watcher started")

        await start_auto_summary_worker()
        logger.info("✅ Auto summaries worker configured")

        task_manager.spawn(
            notifier_service.check_github_release(force=False),
            name="github-update-check",
        )

        logger.info("🚀 ScanScribe is ready!")
    except Exception as e:
        logger.exception("Startup failed: %s", e)
        raise

    yield

    await queue_processor.stop()
    await watcher_service.stop()
    await stop_auto_summary_worker()
    await task_manager.drain(timeout_seconds=10.0)
    await close_async_client()
    logger.info("🛑 ScanScribe shutdown complete")


# Create FastAPI app
app = FastAPI(
    title="ScanScribe",
    description="Audio transcription service with Whisper AI",
    version=__version__,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# Security headers middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob: https://*.basemaps.cartocdn.com https://*.tile.openstreetmap.org; "
        "font-src 'self' data:; "
        "connect-src 'self' ws: wss:; "
        "media-src 'self' blob:;"
    )
    return response

BASE_DIR = Path(__file__).resolve().parent
app.mount("/audio_storage", StaticFiles(directory=str(settings.output_dir)), name="audio_storage")

# React SPA (Vite `base: '/app/'`, see app/frontend/vite.config.ts). Without these routes,
# a refresh on e.g. /app/login hits FastAPI and returns 404 — only client-side routing worked.
_FRONTEND_DIST = (BASE_DIR / "frontend" / "dist").resolve()
_FALLBACK_FRONTEND_DIST = Path("/opt/frontend_dist").resolve()


def get_frontend_dist() -> Path:
    """Resolve the frontend dist directory, falling back to container-baked /opt/frontend_dist if needed."""
    if (_FRONTEND_DIST / "index.html").is_file():
        return _FRONTEND_DIST
    if (_FALLBACK_FRONTEND_DIST / "index.html").is_file():
        # If running in Docker with a host volume mounted at /app/app that lacks dist,
        # copy the container-baked assets over to /app/app/frontend/dist so host is populated.
        try:
            import shutil
            _FRONTEND_DIST.mkdir(parents=True, exist_ok=True)
            for item in _FALLBACK_FRONTEND_DIST.iterdir():
                dest = _FRONTEND_DIST / item.name
                if not dest.exists():
                    if item.is_dir():
                        shutil.copytree(item, dest)
                    else:
                        shutil.copy2(item, dest)
            logger.info("Restored frontend dist assets from /opt/frontend_dist to %s", _FRONTEND_DIST)
        except Exception as exc:
            logger.debug("Failed copying fallback frontend dist: %s", exc)
        return _FALLBACK_FRONTEND_DIST
    return _FRONTEND_DIST


def _spa_index() -> FileResponse:
    dist_dir = get_frontend_dist()
    index = dist_dir / "index.html"
    if not index.is_file():
        raise HTTPException(
            status_code=503,
            detail="React UI not built. From repo root: cd app/frontend && npm ci && npm run build",
        )
    return FileResponse(
        index,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


def _spa_file_or_shell(full_path: str) -> FileResponse:
    """Serve real files under dist (assets/*.js, etc.) or index.html for client routes."""
    if ".." in full_path.split("/"):
        raise HTTPException(status_code=404, detail="Not found")
    base = get_frontend_dist()
    try:
        candidate = (base / full_path).resolve()
    except OSError:
        return _spa_index()
    try:
        candidate.relative_to(base)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not found") from None
    if candidate.is_file():
        return FileResponse(candidate)
    return _spa_index()


# Include routers
app.include_router(auth_router)
app.include_router(settings_router)
app.include_router(logs_router)
app.include_router(maintenance_router)
app.include_router(watcher_router)
app.include_router(upload_router)
app.include_router(users_router)
app.include_router(transcriptions_router)
app.include_router(insights_router)
app.include_router(chat_router)
app.include_router(events_router)
app.include_router(notifications_router)
app.include_router(onboarding_router)



@app.get("/span-store", include_in_schema=False)
def compat_span_store_api(request: Request):
    """Some older UI builds called GET /span-store instead of /api/events/span-store."""
    dest = "/api/events/span-store"
    if request.url.query:
        dest = f"{dest}?{request.url.query}"
    return RedirectResponse(url=dest, status_code=307)


@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}


def _redirect_to_app(path: str) -> RedirectResponse:
    """307 so method/body are preserved if ever used for non-GET (we use GET-only legacy URLs)."""
    return RedirectResponse(url=f"/app{path}", status_code=307)


@app.get("/", include_in_schema=False)
def root():
    """Send users to the React shell, or to account creation on a fresh install."""
    try:
        db = SessionLocal()
        try:
            claimed = db.query(User).count() > 0
        finally:
            db.close()
    except SQLAlchemyError as exc:
        # Never let a database blip turn the landing page into a 500.
        logger.warning("Could not determine first-run state on '/': %s", exc)
        claimed = True

    return RedirectResponse(url="/app/" if claimed else "/app/onboarding", status_code=307)


@app.get("/onboarding", include_in_schema=False)
def legacy_onboarding_redirect():
    return _redirect_to_app("/onboarding")


@app.get("/login", include_in_schema=False)
def legacy_login_redirect():
    return _redirect_to_app("/login")


@app.get("/register", include_in_schema=False)
def legacy_register_redirect():
    return _redirect_to_app("/register")


@app.get("/dashboard", include_in_schema=False)
def legacy_dashboard_redirect():
    return _redirect_to_app("/")


@app.get("/insights", include_in_schema=False)
def legacy_insights_redirect():
    return _redirect_to_app("/insights")


@app.get("/logs", include_in_schema=False)
def legacy_logs_redirect():
    return _redirect_to_app("/logs")


@app.get("/users", include_in_schema=False)
def legacy_users_redirect():
    return _redirect_to_app("/users")


@app.get("/settings", include_in_schema=False)
def legacy_settings_redirect():
    return _redirect_to_app("/settings")


@app.get("/events", include_in_schema=False)
def legacy_events_redirect():
    return _redirect_to_app("/events")


# React Events hub sub-routes (must not be treated as public event_id hex strings).
_EVENTS_SPA_SUBPATHS = frozenset({"monitors", "debug", "span-store"})


@app.get("/events/{event_id}", include_in_schema=False)
def legacy_event_detail_redirect(event_id: str):
    """Legacy URLs without /app prefix → React shell (preserve sub-routes)."""
    if event_id in _EVENTS_SPA_SUBPATHS:
        return _redirect_to_app(f"/events/{event_id}")
    return _redirect_to_app("/events")


@app.get("/app")
def react_app_shell():
    return _spa_index()


@app.get("/app/")
def react_app_shell_slash():
    return _spa_index()


@app.get("/app/{full_path:path}")
def react_app_spa(full_path: str):
    """History fallback: /app/login, /app/dashboard, … → index.html; real paths → files in dist."""
    return _spa_file_or_shell(full_path)
