"""OWNER: M1."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CT_", env_file=".env", extra="ignore")
    database_url: str = "postgresql+asyncpg://ct:ct@localhost:5432/civictrack"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "ct-media"
    jwt_secret: str = "dev-only-change-me"
    qr_hmac_secret: str = "dev-only-change-me"
    verification_window_h: int = 72
    gps_radius_m: int = 150


settings = Settings()
