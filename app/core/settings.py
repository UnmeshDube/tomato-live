from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read runtime configuration without writing secrets to the repository."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr
    listener_database_url: SecretStr | None = None
    jwt_secret_key: SecretStr = Field(min_length=32)
    token_seconds: int = Field(default=3600, ge=60, le=86400)
    enable_eval_endpoints: bool = False
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-20b"
    dispatch_enabled: bool = True
    enable_batching: bool = False
    enable_surge: bool = False
    enable_rate_limits: bool = False
    rate_limit_per_minute: int = Field(120, ge=1, le=1000000)
    radius_meters: int = Field(3000, gt=0)
    location_freshness_seconds: int = Field(60, gt=0)
    offer_timeout_seconds: int = Field(30, gt=0)

    payment_webhook_secret: SecretStr = SecretStr("")
