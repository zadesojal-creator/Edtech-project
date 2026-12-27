from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "SkillBridge AI – Profile Verification Agent"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"

    # Database: defaults to local SQLite; use postgresql+psycopg://... for Supabase
    DATABASE_URL: str = "sqlite:///./skillbridge.db"

    # Auth & JWT
    JWT_SECRET_KEY: str = "dev-only-change-in-production-skillbridge-secret-key-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    PASSWORD_RESET_EXPIRE_MINUTES: int = 15
    FRONTEND_URL: str = "http://localhost:5173"

    # Structured Logging
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"  # json | text
    LOG_FILE_PATH: str = ""  # Optional rotating log file path (e.g., logs/skillbridge.log)

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"

    # Optional external API credentials (never exposed to frontend)
    GITHUB_TOKEN: str = ""
    KAGGLE_USERNAME: str = ""
    KAGGLE_KEY: str = ""
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    ADZUNA_APP_ID: str = ""
    ADZUNA_APP_KEY: str = ""
    ADZUNA_COUNTRY: str = "in"

    # Optional SMTP email delivery configuration (never exposed to frontend)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    SMTP_TIMEOUT_SECONDS: float = 10.0

    # Verification runtime limits (free-tier friendly)
    MAX_CONCURRENT_VERIFICATIONS: int = 4
    HTTP_TIMEOUT_SECONDS: float = 10.0
    MAX_RESPONSE_BYTES: int = 2_097_152  # 2 MB
    EVIDENCE_CACHE_TTL_SECONDS: int = 900  # 15 min
    ENABLE_DEMO_SEED: bool = True

    # Resume upload & private storage configuration
    MAX_RESUME_BYTES: int = 5_242_880  # 5 MB
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_KEY: str = ""
    SUPABASE_RESUME_BUCKET: str = "private-resumes"

    # Isolated code execution configuration
    CODE_EXECUTION_PROVIDER: str = "auto"  # auto | external_api | subprocess_sandbox | disabled
    CODE_EXECUTION_API_URL: str = ""
    CODE_EXECUTION_API_KEY: str = ""
    CODE_COMPILE_TIMEOUT_SECONDS: float = 8.0
    CODE_RUN_MAX_MEMORY_MB: int = 256

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
