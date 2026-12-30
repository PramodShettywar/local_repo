"""Application settings. Every value can be overridden from the environment or .env."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_DIR / ".env", BACKEND_DIR / ".env"), env_ignore_empty=True, extra="ignore"
    )

    # Storage. DATABASE_URL is used only by the loader; the API reads through READONLY_DATABASE_URL.
    var_dir: Path = BACKEND_DIR / "var"
    database_url: str = ""
    readonly_database_url: str = ""
    readonly_db_user: str = "copilot_ro"
    readonly_db_password: str = ""

    # Synthetic data
    data_seed: int = 42
    data_customers: int = Field(3000, ge=200, le=50_000)
    load_public_datasets: bool = True

    # SQL guardrails
    sql_max_rows: int = Field(1000, ge=1, le=10_000)
    sql_timeout_seconds: float = Field(10.0, gt=0, le=120)
    sql_max_joins: int = 8
    sql_max_length: int = 8000
    sql_max_attempts: int = 3

    # LLM. Leaving provider, key or model empty selects demo mode (no LLM is called).
    llm_provider: str = ""  # "anthropic" or "openai"
    llm_model: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openai_base_url: str = ""
    llm_strategy: str = "hybrid"  # "hybrid": rules first, LLM when unsure. "always": LLM writes all SQL.
    llm_share_results: bool = True  # allow result summaries to be sent to the provider for the narrative
    llm_timeout_seconds: float = 60.0
    llm_max_tokens: int = 8000
    llm_calls_per_minute: int = 20
    llm_daily_token_budget: int = 500_000
    llm_price_input_per_mtok: float | None = None
    llm_price_output_per_mtok: float | None = None

    # API
    secret_key: str = ""
    session_max_age_days: int = 30
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    rate_limit_per_minute: int = 240
    chat_rate_limit_per_minute: int = 30
    warm_models: bool = True  # train the data science models in the background at start
    log_level: str = "INFO"
    frontend_dist: Path = PROJECT_DIR / "frontend" / "dist"

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.var_dir / 'bank.db'}"

    @property
    def ro_url(self) -> str:
        return self.readonly_database_url or self.db_url

    @property
    def dialect(self) -> str:
        return "postgres" if self.db_url.startswith("postgres") else "sqlite"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.var_dir.mkdir(parents=True, exist_ok=True)
    return s
