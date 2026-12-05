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
    # M6 vector store: off by default (local dev needs no Qdrant); on in Kubernetes / Compose
    qdrant_enabled: bool = False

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
    analyst_service_url: str = "http://analyst:8008"
    ideation_service_url: str = "http://ideation:8011"
    validators_service_url: str = "http://validators:8012"

    # Hosted LLM provider abstraction
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_base_url: str = ""
    # Used only by M5: where POST /llm/chat/completions is forwarded (the hosted model API)
    llm_upstream_base_url: str = ""
    llm_timeout_seconds: int = 30
    llm_max_retries: int = 2
    # Seconds one LLM call may wait out HTTP 429s (Groq free tier: 8,000 tokens/min shared by
    # the four parallel scorers)
    llm_max_rate_limit_wait_s: float = 180.0

    # Config & rubrics
    verdict_config_path: str = "config/verdict.yaml"
    rubrics_dir: str = "rubrics"

    # How modules talk to each other: "inprocess" (single process, local dev/tests) or
    # "http" (each module is its own container, calls go over the cluster network).
    service_mode: str = "inprocess"
    service_timeout_seconds: float = 30.0
    # Agent containers (M8, M9) make slow model calls, so they get a longer timeout
    agent_service_timeout_seconds: float = 300.0

    # M10 scoring model: when enabled, M9 scorers call M10 POST /score per dimension
    use_scoring_model: bool = False

    # Prompt registry and traces
    prompts_dir: str = "prompts"
    prompt_registry_path: str = "prompts/registry.yaml"
    traces_dir: str = "traces"

    # Budgets & limits (per run, enforced by M3 orchestrator)
    default_run_budget_usd: float = 0.50
    max_tokens_per_run: int = 60000
    max_steps_per_run: int = 80
    max_pages_per_run: int = 60
    rate_limit_per_minute: int = 60

    # Validate step 2: scout on demand (M4 via M5) when the KB has too few matching cards
    scout_on_demand_enabled: bool = True
    scout_on_demand_min_cards: int = 3
    scout_on_demand_limit: int = 10

    @property
    def uses_http_services(self) -> bool:
        return self.service_mode.strip().lower() == "http"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
