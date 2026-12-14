from functools import lru_cache
from pathlib import Path
from typing import List
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=(_BACKEND_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "EyeLock StudyGuard API"
    ENVIRONMENT: str = "development"

    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/eyelock_studyguard"

    JWT_SECRET_KEY: str = "dev-insecure-change-in-production-32chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    CORS_ORIGINS: str = "*"
    PUBLIC_BACKEND_URL: str = ""

    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2:3b"
    OLLAMA_TIMEOUT_SECONDS: int = 180

    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "EyeLock StudyGuard"
    SMTP_USE_TLS: bool = True
    SMTP_TIMEOUT_SECONDS: int = 10
    EMAIL_MAX_RETRIES: int = 3
    EMAIL_RETRY_BASE_SECONDS: int = 60
    RESEND_API_KEY: str = ""
    RESEND_FROM_EMAIL: str = ""
    RESEND_FALLBACK_ENABLED: bool = False
    RESEND_FALLBACK_RECIPIENTS: str = ""
    RESEND_TIMEOUT_SECONDS: int = 5

    FIREBASE_CREDENTIALS_PATH: str = ""
    ENABLE_BACKGROUND_SCHEDULER: bool = True

    @field_validator("ACCESS_TOKEN_EXPIRE_MINUTES")
    @classmethod
    def validate_expire_minutes(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be positive")
        return value

    @field_validator("SMTP_TIMEOUT_SECONDS", "RESEND_TIMEOUT_SECONDS")
    @classmethod
    def validate_email_timeout(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Email provider timeouts must be positive")
        return value

    @property
    def cors_origins_list(self) -> List[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    def resolve_public_backend_url(self, fallback_url: str | None = None) -> str:
        """Resolve public base URL for links sent outside this host, blocking loopback hosts."""
        candidate = (self.PUBLIC_BACKEND_URL or "").strip() or (fallback_url or "").strip()
        if not candidate:
            raise ValueError(
                "PUBLIC_BACKEND_URL must be configured (for example http://10.142.221.32:8000)."
            )
        parsed = urlparse(candidate)
        hostname = (parsed.hostname or "").strip().lower()
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or not hostname:
            raise ValueError("PUBLIC_BACKEND_URL must be a valid http(s) URL.")
        if hostname in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}:
            raise ValueError(
                "PUBLIC_BACKEND_URL cannot use localhost, 127.0.0.1, ::1, or 0.0.0.0. "
                "Configure a reachable LAN IP or public domain instead."
            )
        return candidate.rstrip("/")

    @property
    def smtp_missing_fields(self) -> List[str]:
        missing: List[str] = []
        host = self.SMTP_HOST.strip().lower()
        if not host:
            missing.append("SMTP_HOST")
        if self.SMTP_PORT <= 0:
            missing.append("SMTP_PORT")
        from_email = self.SMTP_FROM_EMAIL.strip().lower()
        if not from_email:
            missing.append("SMTP_FROM_EMAIL")
        elif host.endswith("gmail.com") and from_email.endswith(".local"):
            missing.append("SMTP_FROM_EMAIL")
        is_local_test = host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".local", ".test"))
        if host and not is_local_test:
            if not self.SMTP_USERNAME.strip():
                missing.append("SMTP_USERNAME")
            if not self.SMTP_PASSWORD.strip():
                missing.append("SMTP_PASSWORD")
        elif bool(self.SMTP_USERNAME.strip()) != bool(self.SMTP_PASSWORD.strip()):
            if not self.SMTP_USERNAME.strip():
                missing.append("SMTP_USERNAME")
            if not self.SMTP_PASSWORD.strip():
                missing.append("SMTP_PASSWORD")
        return missing

    @property
    def smtp_configured(self) -> bool:
        return len(self.smtp_missing_fields) == 0

    @property
    def resend_configured(self) -> bool:
        return bool(self.RESEND_API_KEY.strip() and self.RESEND_FROM_EMAIL.strip())

    @property
    def resend_fallback_recipients(self) -> set[str]:
        return {
            recipient.strip().lower()
            for recipient in self.RESEND_FALLBACK_RECIPIENTS.split(",")
            if recipient.strip()
        }

    @property
    def resend_fallback_configured(self) -> bool:
        return bool(
            self.RESEND_FALLBACK_ENABLED
            and self.RESEND_API_KEY.strip()
            and self.RESEND_FROM_EMAIL.strip()
            and self.resend_fallback_recipients
        )

    @property
    def email_delivery_configured(self) -> bool:
        return self.resend_configured or self.smtp_configured


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
