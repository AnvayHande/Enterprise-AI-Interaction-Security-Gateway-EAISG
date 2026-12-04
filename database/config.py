from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_INSECURE_SECRET = "dev-only-change-me"


class Settings(BaseSettings):
    database_url: str = "sqlite:///./eaisg.db"
    environment: str = "development"

    # Authentication
    secret_key: str = DEFAULT_INSECURE_SECRET
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Optional LLM reasoning layer
    openai_api_key: str | None = None

    # Alerting
    escalation_webhook_url: str | None = None
    webhook_timeout_seconds: float = 3.0

    # HTTP / browser access
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Security behaviour
    fail_open_on_scanner_down: bool = False
    enable_request_dedup: bool = False
    dedup_window_minutes: int = 5
    auto_create_tables: bool = True
    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3310

    # Development seeding (only used by scripts/seed_db.py)
    seed_admin_username: str = "admin"
    seed_admin_email: str = "admin@example.com"
    seed_admin_password: str | None = None
    seed_employee_username: str = "employee"
    seed_employee_email: str = "employee@example.com"
    seed_employee_password: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_roles(self) -> set[str]:
        return {"ADMIN", "ANALYST", "EMPLOYEE"}


settings = Settings()
