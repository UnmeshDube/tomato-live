from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read runtime configuration without writing secrets to the repository."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr
    jwt_secret_key: SecretStr = Field(min_length=32)
    token_seconds: int = Field(default=3600, ge=60, le=86400)
    enable_eval_endpoints: bool = False
    dispatch_enabled: bool = False

    payment_webhook_secret: SecretStr = SecretStr("")
