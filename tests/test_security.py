"""Phase 5 tests for sensitive-value masking, log scrubbing, and safe file validation."""

import io
import logging
from pathlib import Path

from PIL import Image
import pytest

from src.security import (
    FileSecurityError,
    SensitiveDataFilter,
    mask_address,
    mask_id_number,
    mask_text_for_logs,
    safe_temp_file,
    sanitize_fields_for_persistence,
    sanitize_filename,
    validate_safe_path,
    validate_uploaded_file,
)


def _sample_png_bytes() -> bytes:
    img = Image.new("RGB", (120, 60), color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_mask_id_number_and_address() -> None:
    assert mask_id_number("KYC-104829") == "******4829"
    assert mask_id_number("DEMO123456") == "******3456"
    assert mask_id_number("AB12") == "**12"
    assert mask_id_number("A1") == "**"
    assert mask_id_number(None) is None

    assert mask_address("42 MG Road, Bengaluru 560001") == "***, Bengaluru 560001"
    assert mask_address("SingleLineStreet") == "[MASKED_ADDRESS]"


def test_logging_filter_scrubs_sensitive_id_numbers() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SensitiveDataFilter())

    test_logger = logging.getLogger("kyc_security_test")
    test_logger.setLevel(logging.INFO)
    test_logger.handlers = [handler]
    test_logger.propagate = False

    test_logger.info("Processed ID %s for demo user", "KYC-104829")
    output = stream.getvalue()
    assert "KYC-104829" not in output
    assert "******4829" in output
    assert "DEMO-552190" not in mask_text_for_logs("User ID DEMO-552190 checked")


def test_sanitize_fields_for_persistence_masks_value_and_candidates() -> None:
    fields = {
        "name": {"value": "Aarav Sharma", "normalized_value": "Aarav Sharma"},
        "id_number": {
            "value": "KYC-104829",
            "normalized_value": "KYC-104829",
            "candidates": [{"value": "DEMO-552190", "confidence": 0.88}],
        },
    }
    sanitized = sanitize_fields_for_persistence(fields)
    assert sanitized["name"]["value"] == "Aarav Sharma"
    assert sanitized["id_number"]["value"] == "******4829"
    assert sanitized["id_number"]["normalized_value"] == "******4829"
    assert sanitized["id_number"]["candidates"][0]["value"] == "*******2190"
    # Ensure original input dictionary was not mutated unexpectedly.
    assert fields["id_number"]["value"] == "KYC-104829"


def test_file_validation_magic_bytes_size_and_path_safety(tmp_path: Path) -> None:
    png_bytes = _sample_png_bytes()
    validated = validate_uploaded_file(
        filename="../../uploads/sample_form.png",
        file_bytes=png_bytes,
        declared_mime_type="image/png",
    )
    assert validated.safe_filename == "sample_form.png"
    assert validated.extension == "png"
    assert validated.mime_type == "image/png"

    # Reject fake PNG (plain text disguised as .png).
    with pytest.raises(FileSecurityError, match="magic bytes"):
        validate_uploaded_file("fake.png", b"hello plain text")

    # Reject PDF bytes disguised as .png.
    with pytest.raises(FileSecurityError, match="does not match extension"):
        validate_uploaded_file("mismatch.png", b"%PDF-1.4\n...")

    # Reject oversized upload.
    with pytest.raises(FileSecurityError, match="exceeds limit"):
        validate_uploaded_file("big.png", png_bytes, max_file_size_bytes=20)

    # Reject unsupported extension.
    with pytest.raises(FileSecurityError, match="Unsupported file extension"):
        validate_uploaded_file("script.exe", png_bytes)

    # Sanitize traversal filename & verify validate_safe_path blocks escape.
    assert sanitize_filename("..\\..\\secret.pdf") == "secret.pdf"
    with pytest.raises(FileSecurityError, match="Path traversal"):
        validate_safe_path(tmp_path, tmp_path / ".." / "outside.png")


def test_safe_temp_file_cleans_up_even_on_error() -> None:
    captured_path: Path | None = None
    with pytest.raises(RuntimeError, match="boom"):
        with safe_temp_file(b"temp-bytes", suffix=".png") as tmp_file:
            captured_path = tmp_file
            assert tmp_file.is_file()
            raise RuntimeError("boom")

    assert captured_path is not None
    assert not captured_path.exists()
