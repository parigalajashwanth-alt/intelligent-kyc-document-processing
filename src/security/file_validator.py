"""Safe file upload validation, path traversal checks, and temp-file handling."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import tempfile
from typing import Iterator, Optional


class FileSecurityError(ValueError):
    """Raised when an uploaded file or path fails security validation."""


_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")

_MAGIC_SIGNATURES: dict[str, tuple[str, ...]] = {
    "jpeg": ("jpg", "jpeg"),
    "png": ("png",),
    "pdf": ("pdf",),
}


@dataclass(frozen=True)
class ValidatedUpload:
    """Verified metadata for an uploaded file."""

    safe_filename: str
    extension: str
    mime_type: str
    size_bytes: int


def sanitize_filename(filename: str) -> str:
    """Strip directory paths and unsafe characters from a user-supplied filename."""
    if not filename or "\x00" in filename:
        raise FileSecurityError("Invalid filename.")

    # Handle both POSIX and Windows separators before taking basename.
    basename = filename.replace("\\", "/").split("/")[-1].strip()
    if not basename or basename in {".", ".."}:
        raise FileSecurityError("Filename cannot be empty or a directory reference.")

    cleaned = _SAFE_FILENAME_RE.sub("_", basename)
    if cleaned.startswith("."):
        cleaned = f"doc{cleaned}"
    return cleaned[:120]


def validate_safe_path(base_dir: Path, target_path: Path) -> Path:
    """Ensure target_path is not a symlink and resolves strictly inside base_dir."""
    if target_path.is_symlink():
        raise FileSecurityError("Symbolic links are not permitted.")
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError as exc:
        raise FileSecurityError(
            "Path traversal attempt blocked: target path escapes base directory."
        ) from exc
    return resolved_target


def detect_mime_type(file_bytes: bytes) -> str:
    """Inspect magic header bytes to determine the true MIME type."""
    if len(file_bytes) >= 3 and file_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(file_bytes) >= 8 and file_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(file_bytes) >= 5 and file_bytes[:5] == b"%PDF-":
        return "application/pdf"
    raise FileSecurityError(
        "Unrecognized or unsupported file content (magic bytes do not match JPG, PNG, or PDF)."
    )


def validate_uploaded_file(
    filename: str,
    file_bytes: bytes,
    declared_mime_type: Optional[str] = None,
    max_file_size_bytes: int = 10 * 1024 * 1024,
    allowed_extensions: tuple[str, ...] = ("jpg", "jpeg", "png", "pdf"),
) -> ValidatedUpload:
    """Validate filename, extension, size, and magic-byte MIME signature."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower().lstrip(".")
    if ext not in allowed_extensions:
        raise FileSecurityError(
            f"Unsupported file extension '.{ext}'. Allowed: {', '.join(allowed_extensions)}."
        )

    if not file_bytes:
        raise FileSecurityError("Uploaded file is empty.")

    size_bytes = len(file_bytes)
    if size_bytes > max_file_size_bytes:
        max_mb = max_file_size_bytes / (1024 * 1024)
        raise FileSecurityError(
            f"File size ({size_bytes} bytes) exceeds limit of {max_mb:.1f} MB."
        )

    detected_mime = detect_mime_type(file_bytes)
    expected_mimes = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "pdf": "application/pdf",
    }
    if expected_mimes.get(ext) != detected_mime:
        raise FileSecurityError(
            f"File content ({detected_mime}) does not match extension '.{ext}'."
        )

    if declared_mime_type:
        declared_clean = declared_mime_type.split(";")[0].strip().lower()
        allowed_declared = {detected_mime}
        if detected_mime == "image/jpeg":
            allowed_declared.add("image/jpg")
        if declared_clean not in allowed_declared and declared_clean != "application/octet-stream":
            raise FileSecurityError(
                f"Declared MIME type '{declared_clean}' conflicts with detected '{detected_mime}'."
            )

    return ValidatedUpload(
        safe_filename=safe_name,
        extension=ext,
        mime_type=detected_mime,
        size_bytes=size_bytes,
    )


@contextmanager
def safe_temp_file(file_bytes: bytes, suffix: str = ".tmp") -> Iterator[Path]:
    """Create a private temporary file (0600) and always remove it on exit."""
    clean_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    fd, raw_path = tempfile.mkstemp(prefix="kyc_tmp_", suffix=clean_suffix)
    temp_path = Path(raw_path)
    try:
        os.chmod(temp_path, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(file_bytes)
        yield temp_path
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
