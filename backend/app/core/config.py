"""Application settings (env vars, optional backend/.env). See backend/.env.example for every key."""
from __future__ import annotations

import os
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
DATA_DIR = REPO_ROOT / "data"
ENV_FILE = BACKEND_DIR / ".env"

DEFAULT_JWT_SECRET = "dev-insecure-change-me-0123456789abcdef0123456789"
DEV_ENVIRONMENTS = frozenset({"dev", "test"})
MIN_JWT_SECRET_LEN = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ENV_FILE), extra="ignore")

    app_name: str = "IntelliDoc AI"
    version: str = "0.1.0"
    environment: str = "dev"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://postgres:@127.0.0.1:5432/intellidoc"
    db_pool_size: int = 10
    db_echo: bool = False

    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 7 * 24 * 3600
    invitation_ttl_seconds: int = 7 * 24 * 3600

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])

    storage_dir: Path = DATA_DIR / "storage"
    faiss_dir: Path = DATA_DIR / "faiss"

    max_upload_mb: int = 50
    max_upload_files: int = 20
    max_pages: int = 200

    # per-IP sliding-window limits (per minute); 0 disables a bucket
    rate_limit_login_per_minute: int = 5            # POST /auth/login per IP
    rate_limit_login_email_per_minute: int = 5      # POST /auth/login per IP + email
    rate_limit_register_per_minute: int = 10        # POST /auth/register and /auth/invitations/accept per IP
    rate_limit_refresh_per_minute: int = 30         # POST /auth/refresh per IP
    rate_limit_upload_per_minute: int = 30
    # account lockout after consecutive failed logins (persisted on users)
    login_lockout_threshold: int = 10
    login_lockout_minutes: int = 15

    # worker / queue
    worker_embedded: bool = False
    worker_poll_interval: float = 1.0
    worker_stale_lock_seconds: int = 1800
    worker_backoff_base_seconds: float = 10.0
    worker_id: str | None = None
    worker_model_sync_seconds: float = 5.0          # how often the worker re-checks active model versions
    retention_purge_interval_minutes: int = 60      # worker retention hard-delete cadence; 0 disables
    retention_purge_batch: int = 100

    # metrics
    metrics_token: str | None = None                # if set, GET /metrics requires "Authorization: Bearer <token>"
    worker_metrics_port: int = 9101                 # worker Prometheus exporter; 0 disables
    worker_metrics_host: str = "127.0.0.1"

    # defaults for organizations.settings
    default_llm_provider: str = "gemini"
    default_redact_pii: bool = True
    default_review_threshold: float = 0.70
    default_retention_days: int = 30
    field_review_threshold: float = 0.60

    # ML facade: "real" -> intellidoc_ml.service.get_ml_service(); tests inject a fake via app.core.ml.set_ml
    ml_backend: str = "real"


@lru_cache
def get_settings() -> Settings:
    return Settings()


class InsecureConfigError(RuntimeError):
    """Raised at startup when a non-dev deployment uses an unsafe configuration."""


def check_security_config(settings: Settings | None = None, warn: Callable[[str], None] | None = None) -> None:
    """Refuse to start outside dev/test with the built-in or a short (<32 chars) JWT secret, because every token
    would then be forgeable. In dev/test the default is allowed and `warn` is called once."""
    s = settings or get_settings()
    env = (s.environment or "").strip().lower()
    is_default = s.jwt_secret == DEFAULT_JWT_SECRET
    if not is_default and len(s.jwt_secret) >= MIN_JWT_SECRET_LEN:
        return
    if env not in DEV_ENVIRONMENTS:
        reason = "the built-in development default" if is_default else f"shorter than {MIN_JWT_SECRET_LEN} chars"
        raise InsecureConfigError(
            f"Refusing to start: ENVIRONMENT={s.environment!r} but JWT_SECRET is {reason}. "
            "Set JWT_SECRET to a random value, e.g. "
            "python -c \"import secrets;print(secrets.token_urlsafe(48))\"")
    if warn is not None:
        what = "the insecure development default" if is_default else "short"
        warn(f"JWT_SECRET is {what}; allowed only because ENVIRONMENT={env!r}. Set JWT_SECRET before deploying.")


def load_env_file_into_environ(path: Path = ENV_FILE) -> int:
    """Export KEY=VALUE lines from backend/.env into os.environ without overriding real env vars, so packages
    that read os.environ directly (the ML package: GEMINI_API_KEY, ML_DATA_DIR, ...) see them too.
    Returns the number of keys added."""
    if not path.is_file():
        return 0
    added = 0
    quotes = ("'", '"')
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in quotes:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            added += 1
    return added
