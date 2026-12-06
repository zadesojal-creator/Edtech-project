from pydantic import BaseModel, Field


class JobDescriptionCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    role_category: str = Field(min_length=2, max_length=120)
    company_name: str | None = Field(default=None, max_length=200)
    raw_description: str | None = Field(default=None, max_length=40000)
    source_url: str | None = Field(default=None, max_length=2048)
    source_type: str | None = Field(default=None, max_length=48)
    mandatory_weight: float = Field(default=0.70, ge=0.1, le=1.0)
    preferred_weight: float = Field(default=0.30, ge=0.0, le=0.9)
    confidence_factor_enabled: bool = True


class ImportStandardRequest(BaseModel):
    standard_id: str


class RoleTargetCreateRequest(BaseModel):
    target_title: str = Field(min_length=2, max_length=200)
    job_role_id: str | None = None
    job_description_id: str | None = None
    priority_rank: int = Field(default=1, ge=1, le=20)


class CompareRolesRequest(BaseModel):
    job_description_ids: list[str] = Field(min_length=1, max_length=10)
