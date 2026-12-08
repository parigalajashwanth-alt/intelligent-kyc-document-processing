"""Centralized configuration for the Intelligent KYC Document Processing system."""

from dataclasses import dataclass
import os
from pathlib import Path
import secrets

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Ephemeral per-process fallback secret for local dev when SESSION_SECRET_KEY is unset.
# Never a static hardcoded string, and production mode refuses empty SESSION_SECRET_KEY.
_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)


def _load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a .env file if it exists."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(PROJECT_ROOT / ".env")


def _resolve_path(raw_path: str) -> Path:
    """Resolve a relative path against PROJECT_ROOT or return an absolute path."""
    path = Path(raw_path)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _parse_bool(raw_val: str, default: bool = False) -> bool:
    if raw_val is None:
        return default
    return raw_val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    app_env: str
    log_level: str
    api_host: str
    api_port: int
    api_base_url: str
    database_path: Path
    upload_dir: Path
    max_file_size_mb: int
    allowed_extensions: tuple[str, ...]
    ocr_engine: str
    ocr_languages: str
    enable_advanced_preprocessing: bool
    confidence_threshold: float
    demo_id_regex: str
    public_demo_mode: bool
    cors_allowed_origins: tuple[str, ...]
    trust_proxy_headers: bool
    trusted_proxy_cidrs: tuple[str, ...]
    public_rate_limit_requests: int
    public_rate_limit_window_sec: int
    login_rate_limit_requests: int
    login_rate_limit_window_sec: int
    session_secret_key: str
    session_ttl_seconds: int
    reviewer_username: str
    reviewer_password_hash: str
    admin_username: str
    admin_password_hash: str
    customer_username: str = ""
    customer_password_hash: str = ""
    customer2_username: str = ""
    customer2_password_hash: str = ""

    @property
    def max_file_size_bytes(self) -> int:
        """Return the maximum upload size in bytes."""
        return self.max_file_size_mb * 1024 * 1024

    def get_configured_users(self) -> dict[str, tuple[str, str]]:
        """Return {username: (role, pbkdf2_hash)} from environment variables."""
        users: dict[str, tuple[str, str]] = {}
        if self.customer_username and self.customer_password_hash:
            users[self.customer_username] = ("customer", self.customer_password_hash)
        if self.customer2_username and self.customer2_password_hash:
            users[self.customer2_username] = ("customer", self.customer2_password_hash)
        if self.reviewer_username and self.reviewer_password_hash:
            users[self.reviewer_username] = ("reviewer", self.reviewer_password_hash)
        if self.admin_username and self.admin_password_hash:
            users[self.admin_username] = ("admin", self.admin_password_hash)
        return users


def get_settings() -> Settings:
    """Build and return application settings from environment variables."""
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    extensions_raw = os.getenv("ALLOWED_EXTENSIONS", "jpg,jpeg,png,pdf")
    allowed_extensions = tuple(
        ext.strip().lower().lstrip(".")
        for ext in extensions_raw.split(",")
        if ext.strip()
    )

    cors_raw = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:8501,http://127.0.0.1:8501",
    )
    cors_origins = tuple(
        origin.strip().rstrip("/")
        for origin in cors_raw.split(",")
        if origin.strip()
    )
    proxy_cidrs_raw = os.getenv("TRUSTED_PROXY_CIDRS", "")
    trusted_proxy_cidrs = tuple(
        cidr.strip() for cidr in proxy_cidrs_raw.split(",") if cidr.strip()
    )

    env_secret = os.getenv("SESSION_SECRET_KEY", "").strip()
    if app_env == "production":
        # Fail closed in production unless a >=32-char secret is explicitly provided.
        session_secret = env_secret if len(env_secret) >= 32 else ""
    elif env_secret:
        session_secret = env_secret
    else:
        session_secret = _EPHEMERAL_DEV_SECRET

    ttl_minutes = int(os.getenv("SESSION_TTL_MINUTES", "60"))

    return Settings(
        app_env=app_env,
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        api_host=os.getenv("API_HOST", "127.0.0.1"),
        api_port=int(os.getenv("API_PORT", "8000")),
        api_base_url=os.getenv("API_BASE_URL", "http://127.0.0.1:8000"),
        database_path=_resolve_path(os.getenv("DATABASE_PATH", "data/kyc_records.db")),
        upload_dir=_resolve_path(os.getenv("UPLOAD_DIR", "data/uploads")),
        max_file_size_mb=int(os.getenv("MAX_FILE_SIZE_MB", "10")),
        allowed_extensions=allowed_extensions,
        ocr_engine=os.getenv("OCR_ENGINE", "tesseract"),
        ocr_languages=os.getenv("OCR_LANGUAGES", "eng"),
        enable_advanced_preprocessing=_parse_bool(
            os.getenv("ENABLE_ADVANCED_PREPROCESSING", "true"), default=True
        ),
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.75")),
        demo_id_regex=os.getenv("DEMO_ID_REGEX", r"^[A-Z]{2,5}-?[0-9]{4,10}$"),
        public_demo_mode=_parse_bool(
            os.getenv("PUBLIC_DEMO_MODE", "true"), default=True
        ),
        cors_allowed_origins=cors_origins,
        trust_proxy_headers=_parse_bool(
            os.getenv("TRUST_PROXY_HEADERS", "false"), default=False
        ),
        trusted_proxy_cidrs=trusted_proxy_cidrs,
        public_rate_limit_requests=int(os.getenv("PUBLIC_RATE_LIMIT_REQUESTS", "20")),
        public_rate_limit_window_sec=int(
            os.getenv("PUBLIC_RATE_LIMIT_WINDOW_SEC", "60")
        ),
        login_rate_limit_requests=int(os.getenv("LOGIN_RATE_LIMIT_REQUESTS", "10")),
        login_rate_limit_window_sec=int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SEC", "60")),
        session_secret_key=session_secret,
        session_ttl_seconds=max(60, ttl_minutes * 60),
        reviewer_username=os.getenv("REVIEWER_USERNAME", "").strip(),
        reviewer_password_hash=os.getenv("REVIEWER_PASSWORD_HASH", "").strip(),
        admin_username=os.getenv("ADMIN_USERNAME", "").strip(),
        admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH", "").strip(),
        customer_username=os.getenv("CUSTOMER_USERNAME", "").strip(),
        customer_password_hash=os.getenv("CUSTOMER_PASSWORD_HASH", "").strip(),
        customer2_username=os.getenv("CUSTOMER2_USERNAME", "").strip(),
        customer2_password_hash=os.getenv("CUSTOMER2_PASSWORD_HASH", "").strip(),
    )
