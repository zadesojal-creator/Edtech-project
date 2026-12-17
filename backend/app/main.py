from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, assessment, auth, eligibility, gap, learning, placement, profiles, recruiter, skills, verification
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.models import assessment_models, drive_management_models, eligibility_models, entities, gap_models, learning_models, recruiter_portal_models, skill_models  # noqa: F401
from app.seed.demo_data import seed_demo_data

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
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


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
    }
