from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    litellm_base_url: str | None = None
    litellm_api_key: str | None = None
    reasoning_model: str = "gpt5.6luna"
    orchestrator_model: str = "enterprise-orchestrator"
    database_url: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str | None = None


settings = Settings()
