from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Either a full SQLAlchemy URL, or leave empty and set the POSTGRES_* values below
    # (preferred: passwords with special characters such as @ / # % need no escaping).
    database_url: str = ""
    postgres_host: str = ""
    postgres_port: int = 5432
    postgres_user: str = "hub"
    postgres_password: str = ""
    postgres_db: str = "hub"
    db_connect_attempts: int = 30
    # Used to encrypt stored UniFi API keys. Generate with:
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    hub_secret_key: str = ""
    # Shared token in the webhook URL: /api/webhooks/unifi/{token}
    webhook_token: str = "change-me"
    # The first administrator, created on a fresh install. After that, users are managed in the
    # web app (Administration → Users) and these values are not read again. With no password, the
    # web app asks whoever opens it first to create the administrator.
    hub_username: str = "admin"
    hub_password: str = ""
    # Published ports (applied by docker compose). Shown under Administration for reference.
    hub_port: int = 8000
    grafana_port: int = 3000
    # Delete site snapshots and ISP samples older than this many days (0 keeps everything).
    # Alarms, cases and AI runs are never pruned automatically.
    retention_days: int = 365
    log_level: str = "INFO"

    # UniFi accounts (API keys) and their sites are added in the web app, never from .env.
    unifi_api_base: str = "https://api.ui.com"
    poll_interval_seconds: int = 300
    scheduler_enabled: bool = True

    # LLM providers
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-5"
    openai_base_url: str = ""
    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = "qwen3"
    default_llm_provider: str = "anthropic"

    grafana_public_url: str = "http://localhost:3000"
    # How the hub itself reaches Grafana's API to list dashboards (http://grafana:3000 inside
    # docker compose). Empty uses grafana_public_url. Authenticates with a service account token
    # if set, else with Grafana's admin account (GRAFANA_ADMIN_USER / GRAFANA_ADMIN_PASSWORD).
    grafana_api_url: str = ""
    grafana_api_token: str = ""
    grafana_admin_user: str = "admin"
    grafana_admin_password: str = ""
    # Folder with the built web interface (index.html + assets). Found automatically when empty.
    web_dir: str = ""

    def problems(self) -> list[str]:
        """Settings that are unsafe for a production instance, as human-readable warnings."""
        out = []
        if not self.hub_secret_key:
            out.append("HUB_SECRET_KEY is empty: UniFi API keys cannot be stored.")
        if self.webhook_token in WEAK_TOKENS or len(self.webhook_token) < 16:
            out.append("The webhook token is a default or short value: anyone can post fake alarms. "
                       "Set a long random one under Administration → Settings.")
        return out


WEAK_TOKENS = {"change-me", "change-me-to-a-long-random-string", ""}


@lru_cache
def get_settings() -> Settings:
    return Settings()
