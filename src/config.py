"""Centralized configuration for the Intelligent KYC Document Processing system."""

from dataclasses import dataclass
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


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

    @property
    def max_file_size_bytes(self) -> int:
        """Return the maximum upload size in bytes."""
        return self.max_file_size_mb * 1024 * 1024


def get_settings() -> Settings:
    """Build and return application settings from environment variables."""
    extensions_raw = os.getenv("ALLOWED_EXTENSIONS", "jpg,jpeg,png,pdf")
    allowed_extensions = tuple(
        ext.strip().lower().lstrip(".")
        for ext in extensions_raw.split(",")
        if ext.strip()
    )
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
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
        enable_advanced_preprocessing=os.getenv(
            "ENABLE_ADVANCED_PREPROCESSING", "true"
        ).lower()
        in {"1", "true", "yes", "on"},
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.75")),
        demo_id_regex=os.getenv("DEMO_ID_REGEX", r"^[A-Z]{2,5}-?[0-9]{4,10}$"),
    )
