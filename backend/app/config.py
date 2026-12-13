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
    # Sign-in for the hub UI and API (HTTP Basic). Leave HUB_PASSWORD empty to turn it off,
    # e.g. behind a reverse proxy that already authenticates. Webhooks and /api/health stay open.
    hub_username: str = "admin"
    hub_password: str = ""
    # Delete site snapshots and ISP samples older than this many days (0 keeps everything).
    # Alarms, cases and AI runs are never pruned automatically.
    retention_days: int = 365
    log_level: str = "INFO"

    unifi_api_base: str = "https://api.ui.com"
    # Optional: bootstraps a connection on startup so the hub works with env only.
    unifi_api_key: str = ""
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
    # Folder with the built web interface (index.html + assets). Found automatically when empty.
    web_dir: str = ""

    def problems(self) -> list[str]:
        """Settings that are unsafe for a production instance, as human-readable warnings."""
        out = []
        if not self.hub_secret_key:
            out.append("HUB_SECRET_KEY is empty: UniFi API keys cannot be stored.")
        if self.webhook_token in WEAK_TOKENS or len(self.webhook_token) < 16:
            out.append("WEBHOOK_TOKEN is a default or short value: anyone can post fake alarms. Use a long random string.")
        if not self.hub_password:
            out.append("HUB_PASSWORD is empty: the hub UI and API are open to anyone on the network.")
        return out


WEAK_TOKENS = {"change-me", "change-me-to-a-long-random-string", ""}


@lru_cache
def get_settings() -> Settings:
    return Settings()
