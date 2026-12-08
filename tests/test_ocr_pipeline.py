"""Phase 2 unit and integration tests for preprocessing and real Tesseract OCR."""

import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from src.ocr_engine import (
    DocumentReadError,
    get_available_ocr_languages,
    preprocess_image,
    process_document_bytes,
    process_document_file,
    resolve_ocr_languages,
    resolve_tesseract_cmd,
    run_ocr_on_image,
)


def _create_synthetic_kyc_pil(
    lines: list[str] | None = None, size: tuple[int, int] = (1000, 500)
) -> Image.Image:
    """Create a clean, fictional synthetic document image for OCR tests."""
    if lines is None:
        lines = [
            "HORIZON BANK - KYC APPLICATION FORM",
            "Full Name: Aarav Sharma",
            "Date: 15-08-2025",
            "ID Number: KYC-104829",
            "Address: 42 MG Road, Bengaluru 560001",
        ]
    image = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=28)
    y = 50
    for line in lines:
        draw.text((50, y), line, fill="black", font=font)
        y += 65
    return image


def _pil_to_bgr(pil_image: Image.Image) -> np.ndarray:
    """Convert a PIL RGB image into an OpenCV BGR array."""
    return cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2BGR)


def _pil_to_bytes(pil_image: Image.Image, fmt: str) -> bytes:
    """Encode a PIL image to PNG or JPEG bytes."""
    buf = io.BytesIO()
    pil_image.save(buf, format=fmt)
    return buf.getvalue()


def test_tesseract_binary_and_languages() -> None:
    cmd = resolve_tesseract_cmd()
    assert Path(cmd).is_file()
    langs = get_available_ocr_languages()
    assert "eng" in langs
    # Missing optional language (unless installed) should still resolve cleanly.
    resolved = resolve_ocr_languages("eng+nonexistent_lang")
    assert "eng" in resolved


def test_preprocessing_blur_detection_and_upscaling() -> None:
    small_pil = _create_synthetic_kyc_pil(size=(600, 300))
    sharp_bgr = _pil_to_bgr(small_pil)
    blurry_bgr = cv2.GaussianBlur(sharp_bgr, (15, 15), 5.0)

    sharp_prep = preprocess_image(sharp_bgr, enable_advanced=True)
    blurry_prep = preprocess_image(blurry_bgr, enable_advanced=True)

    assert sharp_prep.scale_factor > 1.0
    assert sharp_prep.blur_score > blurry_prep.blur_score
    assert blurry_prep.is_blurry is True
    assert blurry_prep.enhanced is True


@pytest.mark.parametrize("tilt_deg", [4.0, -4.0])
def test_preprocessing_deskew_and_optional_disable(tilt_deg: float) -> None:
    base_bgr = _pil_to_bgr(_create_synthetic_kyc_pil())
    h, w = base_bgr.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), tilt_deg, 1.0)
    tilted_bgr = cv2.warpAffine(
        base_bgr, matrix, (w, h), borderValue=(255, 255, 255)
    )

    prep_enabled = preprocess_image(tilted_bgr, enable_advanced=True)
    assert prep_enabled.deskewed is True
    assert abs(prep_enabled.skew_angle_deg - tilt_deg) < 1.0

    prep_disabled = preprocess_image(tilted_bgr, enable_advanced=False)
    assert prep_disabled.deskewed is False
    assert prep_disabled.enhanced is False


@pytest.mark.parametrize("fmt,ext", [("PNG", "png"), ("JPEG", "jpg")])
def test_real_ocr_on_png_and_jpeg_bytes(fmt: str, ext: str) -> None:
    pil_img = _create_synthetic_kyc_pil()
    raw_bytes = _pil_to_bytes(pil_img, fmt=fmt)

    result = process_document_bytes(
        file_bytes=raw_bytes,
        filename=f"synthetic_form.{ext}",
        languages="eng",
        enable_advanced_preprocessing=True,
    )

    assert result.page_count == 1
    assert result.file_type == ext
    assert result.total_processing_time_sec > 0.0
    assert result.pages_per_minute > 0.0
    assert 0.0 < result.average_confidence <= 1.0

    page = result.pages[0]
    assert "Aarav" in page.full_text
    assert "Sharma" in page.full_text
    assert "KYC-104829" in page.full_text
    assert len(page.words) >= 10
    assert len(page.lines) >= 4

    for word in page.words:
        assert 0.0 <= word.confidence <= 1.0
        assert 0 <= word.bbox.x < page.width
        assert 0 <= word.bbox.y < page.height
        assert word.bbox.width > 0
        assert word.bbox.height > 0
        assert word.bbox.x + word.bbox.width <= page.width
        assert word.bbox.y + word.bbox.height <= page.height


def test_real_ocr_on_multipage_pdf() -> None:
    page1 = _create_synthetic_kyc_pil(
        lines=["KYC PAGE ONE", "Full Name: Meera Nair", "ID Number: DEMO-771204"]
    )
    page2 = _create_synthetic_kyc_pil(
        lines=["KYC PAGE TWO", "Date: 01-12-2025", "Address: 18 Park Street, Pune"]
    )
    pdf_buf = io.BytesIO()
    page1.save(pdf_buf, format="PDF", save_all=True, append_images=[page2])

    result = process_document_bytes(
        file_bytes=pdf_buf.getvalue(),
        filename="synthetic_multipage.pdf",
    )

    assert result.page_count == 2
    assert result.file_type == "pdf"
    assert "Meera" in result.pages[0].full_text
    assert "DEMO-771204" in result.pages[0].full_text
    assert "Pune" in result.pages[1].full_text
    assert result.total_processing_time_sec > 0.0


def test_error_handling_for_invalid_inputs(tmp_path: Path) -> None:
    with pytest.raises(DocumentReadError, match="Unsupported file type"):
        process_document_bytes(b"hello", "notes.txt")

    with pytest.raises(DocumentReadError, match="empty"):
        process_document_bytes(b"", "empty.png")

    with pytest.raises(DocumentReadError, match="exceeds maximum"):
        process_document_bytes(
            b"x" * 200, "large.png", max_file_size_bytes=100
        )

    with pytest.raises(DocumentReadError, match="Could not decode image"):
        process_document_bytes(b"not-a-valid-image", "corrupt.jpg")

    with pytest.raises(DocumentReadError, match="Could not open PDF"):
        process_document_bytes(b"%PDF-corrupted", "broken.pdf")

    with pytest.raises(DocumentReadError, match="not found"):
        process_document_file(tmp_path / "missing.png")


def test_direct_image_ocr_benchmark_under_cpu_target() -> None:
    bgr = _pil_to_bgr(_create_synthetic_kyc_pil())
    page_result = run_ocr_on_image(bgr)
    assert page_result.processing_time_sec < 3.0
    assert page_result.average_confidence > 0.5
