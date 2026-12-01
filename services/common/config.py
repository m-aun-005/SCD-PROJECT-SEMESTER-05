from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings shared by backend services."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    service_name: str = "gateway"
    log_level: str = "INFO"

    # Database & cache (container DNS defaults; override via env for local/tests)
    database_url: str = (
        "postgresql+psycopg://idea_user:change_me_local@postgres:5432/idea_validator"
    )
    redis_url: str = "redis://redis:6379/0"
    cache_ttl_seconds: int = 1800
    qdrant_url: str = "http://qdrant:6333"

    # Authentication
    jwt_secret_key: str = "dev-only-insecure-secret-change-before-production-32chars"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120

    # Internal service URLs
    verdict_service_url: str = "http://verdict:8001"
    orchestrator_service_url: str = "http://orchestrator:8002"
    tools_service_url: str = "http://tools:8003"
    kb_service_url: str = "http://kb:8004"
    scorer_service_url: str = "http://scorer:8005"
    critic_service_url: str = "http://critic:8006"
    agentops_service_url: str = "http://agentops:8007"

    # Hosted LLM provider abstraction
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: int = 30
    llm_max_retries: int = 2

    # Config & rubrics
    verdict_config_path: str = "config/verdict.yaml"
    rubrics_dir: str = "rubrics"

    # Budgets & limits
    default_run_budget_usd: float = 0.50
    rate_limit_per_minute: int = 60


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
