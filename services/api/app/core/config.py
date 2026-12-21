"""OWNER: M1. All runtime configuration comes from env vars prefixed CT_ (secrets via env only)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CT_", env_file=".env", extra="ignore")

    env: str = "dev"  # dev | test | prod
    database_url: str = "postgresql+asyncpg://ct:ct@localhost:5432/civictrack"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "ct-media"
    s3_access_key: str = "civictrack"
    s3_secret_key: str = "ctctctct"

    jwt_secret: str = "dev-only-change-me"
    jwt_access_min: int = 15
    jwt_refresh_days: int = 7
    qr_hmac_secret: str = "dev-only-change-me"
    # 32-byte hex key for AES-GCM phone encryption; HMAC salt for phone_hash (rotates every 90 days).
    phone_enc_key_hex: str = "00" * 32
    phone_hash_salt: str = "dev-only-salt"
    phone_salt_epoch_days: int = 90
    retention_days: int = 90

    webhook_secret: str = "dev-only-webhook-secret"  # shared secret header X-CT-Webhook-Secret for SMS/IVR vendors
    sms_vendor: str = "sandbox"  # sandbox | exotel | gupshup | twilio
    public_base_url: str = "http://localhost:5173"
    ivr_number: str = "080-4718-0000"
    sms_shortcode: str = "56767"
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    max_body_bytes: int = 2_000_000

    verification_window_h: int = 72
    gps_radius_m: int = 150
    gps_max_accuracy_m: float = 100.0
    reachability_threshold: float = 0.5
    p_good_working: float = 0.8
    local_tz_offset_min: int = 330  # IST, used for solicitation quiet hours

    # rate limits (token buckets)
    rl_reports_per_h_device: int = 5
    rl_votes_per_day_rater: int = 20
    rl_signal_per_day_device: int = 60

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
