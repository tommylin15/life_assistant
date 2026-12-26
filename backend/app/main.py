import asyncio
import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import config as app_config
from app.api.line import router as line_router
from app.api.activity import router as activity_router
from app.api.auth import SESSION_COOKIE, router as auth_router
from app.api.gemini_text import router as gemini_text_router
from app.api.inbox import router as inbox_router
from app.api.inbox_articles import router as inbox_articles_router
from app.api.drive import router as drive_router
from app.api.drive_file_manager import router as drive_file_manager_router
from app.api.drive_note_import import router as drive_note_import_router
from app.api.google_integrations import router as google_integrations_router
from app.api.life_calendar import router as life_calendar_router, feed_router as life_calendar_feed_router
from app.api.gmail_radar import router as gmail_radar_router
from app.api.google_project import router as google_project_router
from app.api.free_events import router as free_events_router
from app.api.curated import router as curated_router
from app.api.curated_actions import router as curated_actions_router
from app.api.food_discounts import router as food_discounts_router
from app.api.map_explorer import router as map_explorer_router
from app.api.ui_policies import router as ui_policies_router, feature_gate
from app.api.admin_batch_reports import router as admin_batch_reports_router
from app.api.release_notes import router as release_notes_router
from fastapi import Depends
from app.api.habits import router as habits_router
from app.api.notes import router as notes_router
from app.api.projects import router as projects_router
from app.api.shopping import router as shopping_router
from app.api.tasks import router as tasks_router
from app.api.templates import router as templates_router
from app.confirmation import CONFIRMATION_HEADER, confirmation_requirement, confirmation_satisfied
from app.db import session as db_session
from app.db.session import engine
from app.services.gmail_local_classifier import active_classifier_version
from app.errors import (
    ApiError,
    api_error_handler,
    http_exception_handler,
    normalize_request_id,
    reset_request_id,
    set_request_id,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.models import migration_support as _migration_support  # noqa: F401
app = FastAPI(title="Life Assistant API", version="0.1.0", debug=False)

_DEFAULT_CORS_ORIGINS = (
    "https://gen-lang-client-0593591102.web.app",
    "https://life-assistant-v3-stage-tl15.web.app",
)


def _allowed_cors_origins() -> list[str]:
    origins: list[str] = list(_DEFAULT_CORS_ORIGINS)
    frontend_url = (app_config.settings.frontend_url or "").strip().rstrip("/")
    if frontend_url.startswith(("http://", "https://")) and frontend_url not in origins:
        origins.append(frontend_url)
    extra = os.environ.get("CORS_ALLOWED_ORIGINS", "")
    for item in extra.split(","):
        cleaned = item.strip().rstrip("/")
        if cleaned.startswith(("http://", "https://")) and cleaned not in origins:
            origins.append(cleaned)
    return origins


app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_cors_origins(),
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "Origin",
        "X-Request-ID",
        "X-Requested-With",
        CONFIRMATION_HEADER,
    ],
    expose_headers=["X-Request-ID"],
)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(self), camera=(), microphone=()",
    "X-Permitted-Cross-Domain-Policies": "none",
}


def _apply_security_headers(response) -> None:
    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = normalize_request_id(request.headers.get("X-Request-ID"))
    request.state.request_id = request_id
    token = set_request_id(request_id)
    try:
        requirement = confirmation_requirement(request.method, request.url.path)
        authenticated_session = request.cookies.get(SESSION_COOKIE, "").startswith(("id:", "se:", "ln:"))
        if (
            requirement is not None
            and authenticated_session
            and not confirmation_satisfied(
                request.method,
                request.url.path,
                request.headers.get(CONFIRMATION_HEADER),
            )
        ):
            response = JSONResponse(
                status_code=409,
                content={
                    "error": {
                        "code": "confirmation_required",
                        "message": "Explicit user confirmation is required",
                        "request_id": request_id,
                    }
                },
            )
            response.headers["X-Request-ID"] = request_id
            _apply_security_headers(response)
            return response

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        _apply_security_headers(response)
        return response
    finally:
        reset_request_id(token)


app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


@app.on_event("startup")
async def startup():
    # Only model-enabled images opt into this gate; default Life rules-only
    # images have no local checkpoint path and behave as before.
    if os.environ.get("GMAIL_RADAR_LOCAL_MODEL_PATH"):
        version = await asyncio.to_thread(active_classifier_version)
        if not version.endswith("-sem"):
            raise RuntimeError("offline_gmail_model_unavailable")
        logging.info("gmail_onnx_runtime_ready version=%s", version)
    try:
        # Never apply DDL from a live API instance. 0%-traffic candidates can
        # start before release migrations; create_all would silently create
        # new tables without advancing Alembic, breaking the next upgrade.
        await db_session.check_database()
    except Exception as exc:
        logging.error(
            "DB startup error type=%s category=%s",
            type(exc).__name__,
            db_session.database_error_kind(exc),
        )


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    try:
        await asyncio.wait_for(db_session.check_database(), timeout=5)
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "database": "unavailable",
                "diagnostic": {
                    "target": db_session.database_target_kind(),
                    "error": db_session.database_error_kind(exc),
                    "bundle_format": app_config.BUNDLE_FORMAT,
                    "bundle_shape": app_config.BUNDLE_SHAPE,
                    "bundle_password_key_hints": app_config.BUNDLE_PASSWORD_KEY_HINTS,
                    "bundle_key_hints": app_config.BUNDLE_KEY_HINTS,
                },
            },
        )
    if os.environ.get("GMAIL_RADAR_LOCAL_MODEL_PATH"):
        version = await asyncio.to_thread(active_classifier_version)
        if not version.endswith("-sem"):
            return JSONResponse(status_code=503, content={"status": "unavailable", "gmail_model": "unavailable"})
        return {"status": "ok", "database": "ok", "gmail_model": "local_semantic_ready"}
    return {"status": "ok", "database": "ok"}


app.include_router(auth_router)
app.include_router(gemini_text_router, prefix="/api/v1")
app.include_router(inbox_router, prefix="/api/v1", dependencies=[Depends(feature_gate("life_inbox"))])
app.include_router(inbox_articles_router, prefix="/api/v1", dependencies=[Depends(feature_gate("life_inbox"))])
CORE_FEATURE_GATES = {key: feature_gate(key) for key in ("projects", "notes", "habits", "shopping")}
DRIVE_FEATURE_GATE = feature_gate("drive")
app.include_router(tasks_router, prefix="/api/v1", dependencies=[Depends(feature_gate("tasks"))])
app.include_router(projects_router, prefix="/api/v1", dependencies=[Depends(CORE_FEATURE_GATES["projects"])])
app.include_router(notes_router, prefix="/api/v1", dependencies=[Depends(CORE_FEATURE_GATES["notes"])])
app.include_router(habits_router, prefix="/api/v1", dependencies=[Depends(CORE_FEATURE_GATES["habits"])])
app.include_router(shopping_router, prefix="/api/v1", dependencies=[Depends(CORE_FEATURE_GATES["shopping"])])
app.include_router(templates_router, prefix="/api/v1")
app.include_router(drive_router, prefix="/api/v1", dependencies=[Depends(DRIVE_FEATURE_GATE)])
app.include_router(drive_file_manager_router, prefix="/api/v1", dependencies=[Depends(DRIVE_FEATURE_GATE)])
app.include_router(drive_note_import_router, prefix="/api/v1", dependencies=[Depends(DRIVE_FEATURE_GATE)])
app.include_router(gmail_radar_router, prefix="/api/v1", dependencies=[Depends(feature_gate("gmail_radar"))])
app.include_router(google_integrations_router, prefix="/api/v1", dependencies=[Depends(feature_gate("integrations"))])
app.include_router(life_calendar_router, prefix="/api/v1", dependencies=[Depends(feature_gate("calendar"))])
app.include_router(life_calendar_feed_router, prefix="/api/v1")
app.include_router(google_project_router, prefix="/api/v1", dependencies=[Depends(feature_gate("integrations"))])
app.include_router(activity_router, prefix="/api/v1")
app.include_router(free_events_router, prefix="/api/v1")

app.include_router(curated_router, prefix="/api/v1")
app.include_router(curated_actions_router, prefix="/api/v1")
app.include_router(food_discounts_router, prefix="/api/v1")
app.include_router(map_explorer_router, prefix="/api/v1")
app.include_router(ui_policies_router, prefix="/api/v1")
app.include_router(admin_batch_reports_router, prefix="/api/v1")
app.include_router(release_notes_router, prefix="/api/v1")


app.include_router(line_router, prefix="/api/v1")
