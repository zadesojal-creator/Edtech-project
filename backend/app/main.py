from contextlib import asynccontextmanager
import time
import uuid
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import admin, analytics, assessment, auth, credentials, eligibility, gap, governance, industry, learning, placement, profiles, recruiter, skills, tnp, verification
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.logging_config import configure_logging, get_app_logger, request_id_ctx
from app.models import analytics_models, assessment_models, credentials_models, drive_management_models, eligibility_models, entities, gap_models, governance_models, industry_models, learning_models, recruiter_portal_models, skill_models, tnp_models  # noqa: F401
from app.seed.demo_data import seed_demo_data
from app.services.adapters.registry import ensure_platform_integrations_seeded
from app.services.assessment.question_bank import ensure_question_bank_seeded
from app.services.gap.taxonomy import ensure_taxonomy_mappings_seeded
from app.services.skills.dictionaries import ensure_skill_catalog_seeded

settings = get_settings()
configure_logging()
logger = get_app_logger("api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.ENVIRONMENT.lower() == "production" and settings.JWT_SECRET_KEY.startswith("dev-only-"):
        raise RuntimeError("Unsafe default JWT_SECRET_KEY cannot be used in production.")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # Always seed core non-demo reference catalogs even when ENABLE_DEMO_SEED=false
        ensure_platform_integrations_seeded(db)
        ensure_skill_catalog_seeded(db)
        ensure_taxonomy_mappings_seeded(db)
        ensure_question_bank_seeded(db)
        if settings.ENABLE_DEMO_SEED:
            seed_demo_data(db)
    except Exception:
        logger.exception(
            "Startup reference seeding failed",
            extra={"fields": {"event": "startup_seed_error"}},
        )
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    raw_req_id = request.headers.get("X-Request-ID", "").strip()
    req_id = raw_req_id[:64] if raw_req_id and raw_req_id.replace("-", "").isalnum() else str(uuid.uuid4())
    token = request_id_ctx.set(req_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.exception(
            "Unhandled server exception",
            extra={
                "fields": {
                    "event": "http_unhandled_error",
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                    "client_ip": request.client.host if request.client else None,
                }
            },
        )
        request_id_ctx.reset(token)
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred.", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers["X-Request-ID"] = req_id

    if request.url.path != "/api/health" or response.status_code >= 400:
        log_fn = logger.error if response.status_code >= 500 else (logger.warning if response.status_code >= 400 else logger.info)
        log_fn(
            f"{request.method} {request.url.path} -> {response.status_code} ({duration_ms}ms)",
            extra={
                "fields": {
                    "event": "http_request",
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                    "client_ip": request.client.host if request.client else None,
                }
            },
        )
    request_id_ctx.reset(token)
    return response

app.include_router(auth.router)
app.include_router(profiles.router)
app.include_router(verification.router)
app.include_router(admin.router)
app.include_router(recruiter.router)
app.include_router(skills.router)
app.include_router(gap.router)
app.include_router(learning.router)
app.include_router(assessment.router)
app.include_router(eligibility.router)
app.include_router(placement.router)
app.include_router(tnp.router)
app.include_router(analytics.router)
app.include_router(industry.router)
app.include_router(governance.router)
app.include_router(credentials.reports_router)
app.include_router(credentials.accreditation_router)
app.include_router(credentials.credentials_router)


@app.get("/api/health")
def health_check():
    db_status = "connected"
    dialect = engine.dialect.name
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
    except Exception:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "service": settings.APP_NAME,
                "version": settings.APP_VERSION,
                "environment": settings.ENVIRONMENT,
                "database": "unavailable",
                "dialect": dialect,
            },
        )
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "database": db_status,
        "dialect": dialect,
    }
