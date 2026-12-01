from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelPrice(BaseModel):
    input: float
    output: float
    cache_read: float
    cache_write: float


# USD per million tokens, cache writes at the 5-minute rate. Batch requests cost half of
# every price. The last three are where a refusal fallback can land.
PRICES: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00),
    "claude-sonnet-5-5": ModelPrice(input=2.00, output=10.00, cache_read=0.10, cache_write=2.50),
    "claude-opus-5": ModelPrice(input=5.00, output=25.00, cache_read=0.50, cache_write=6.25),
    "claude-opus-4-8": ModelPrice(input=5.00, output=25.00, cache_read=0.50, cache_write=6.25),
    "claude-sonnet-5": ModelPrice(input=2.00, output=10.00, cache_read=0.20, cache_write=2.50),
}


MIN_STUDY_MINUTES = 60
MAX_STUDY_MINUTES = 3000

# Estimated minutes per answer, not measured.
ITEM_MINUTES: dict[str, float] = {"mc": 0.7, "true_false": 0.5, "cloze": 0.8, "free": 2.5}
ITEM_MIX: dict[str, float] = {"mc": 0.5, "true_false": 0.15, "cloze": 0.15, "free": 0.2}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STUDYRUN_",
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://studyrun:studyrun@localhost:5432/studyrun"
    log_level: str = "INFO"
    timezone: str = "Europe/Berlin"
    worker_enabled: bool = True

    anthropic_api_key: str = ""
    model_generate: str = "claude-opus-5-5"
    model_verify: str = "claude-sonnet-5-5"
    model_grade: str = "claude-opus-5-5"

    daily_ai_cap_usd: float = Field(default=0.50, ge=0)
    daily_exam_cap_usd: float = Field(default=2.00, ge=0)
    generation_daily_budget_usd: float = Field(default=10.00, ge=0)
    generation_confirm_usd: float = Field(default=5.00, ge=0)
    generation_estimate_usd_per_page: float = Field(default=0.025, ge=0)
    generation_max_in_flight: int = Field(default=3, ge=1)

    run_review_cap: int = Field(default=8, ge=0)
    weekly_goal_days: int = Field(default=4, ge=1, le=7)
    run_new_items: int = Field(default=4, ge=0)
    study_minutes_per_week: int = Field(default=360, ge=MIN_STUDY_MINUTES, le=MAX_STUDY_MINUTES)
    # Reviews per new item over its first weeks with FSRS at 90 % retention.
    review_factor: float = Field(default=4, ge=0)

    max_chapter_pages: int = Field(default=40, ge=1)
    chapter_window_pages: int = Field(default=15, ge=1)

    upload_max_bytes: int = Field(default=50 * 1024 * 1024, ge=1)
    # Both documents travel base64-encoded in one request, which the API caps at 32 MB
    # and 100 PDF pages.
    exam_upload_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    exam_max_pages: int = Field(default=100, ge=1)
    answer_image_max_bytes: int = Field(default=3 * 1024 * 1024, ge=1)
    # The pages go base64-encoded into one grading request, which the API caps at 32 MB.
    answer_total_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    answer_max_pages: int = Field(default=10, ge=1)
