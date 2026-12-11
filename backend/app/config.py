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


@lru_cache
def get_settings() -> Settings:
    return Settings()
