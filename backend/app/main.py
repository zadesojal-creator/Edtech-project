from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes import admin, analytics, assessment, auth, credentials, eligibility, gap, governance, industry, learning, placement, profiles, recruiter, skills, tnp, verification
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.models import analytics_models, assessment_models, credentials_models, drive_management_models, eligibility_models, entities, gap_models, governance_models, industry_models, learning_models, recruiter_portal_models, skill_models, tnp_models  # noqa: F401
from app.seed.demo_data import seed_demo_data

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.ENVIRONMENT.lower() == "production" and settings.JWT_SECRET_KEY.startswith("dev-only-"):
        raise RuntimeError("Unsafe default JWT_SECRET_KEY cannot be used in production.")
    Base.metadata.create_all(bind=engine)
    if settings.ENABLE_DEMO_SEED:
        db = SessionLocal()
        try:
            seed_demo_data(db)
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
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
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
