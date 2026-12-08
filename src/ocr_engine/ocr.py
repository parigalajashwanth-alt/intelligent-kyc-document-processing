"""Tesseract OCR wrapper, PDF rasterization, and timing metrics."""

from dataclasses import asdict, dataclass
import logging
from pathlib import Path
import shutil
import time
from typing import Optional

import cv2
import numpy as np
import pypdfium2 as pdfium
import pytesseract

from src.ocr_engine.preprocessing import (
    ImageLoadError,
    load_image_from_bytes,
    preprocess_image,
)

logger = logging.getLogger(__name__)


class OCREngineError(RuntimeError):
    """Raised when Tesseract OCR is missing or fails to execute."""


class DocumentReadError(ValueError):
    """Raised when an uploaded file cannot be validated or decoded."""


@dataclass(frozen=True)
class BoundingBox:
    """Pixel bounding box aligned to the page preview image."""

    x: int
    y: int
    width: int
    height: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class OCRWord:
    """Single word extracted by OCR with actual confidence in [0.0, 1.0]."""

    text: str
    confidence: float
    bbox: BoundingBox
    block_num: int
    par_num: int
    line_num: int
    word_num: int

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
            "block_num": self.block_num,
            "par_num": self.par_num,
            "line_num": self.line_num,
            "word_num": self.word_num,
        }


@dataclass(frozen=True)
class OCRLine:
    """Reconstructed text line with combined bounding box and average confidence."""

    text: str
    confidence: float
    bbox: BoundingBox
    words: list[OCRWord]

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
            "word_count": len(self.words),
        }


@dataclass
class PageOCRResult:
    """OCR output and quality metrics for one document page."""

    page_number: int
    width: int
    height: int
    full_text: str
    words: list[OCRWord]
    lines: list[OCRLine]
    average_confidence: float
    processing_time_sec: float
    blur_score: float
    is_blurry: bool
    skew_angle_deg: float
    deskewed: bool
    enhanced: bool
    preview_image: Optional[np.ndarray] = None

    def to_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "width": self.width,
            "height": self.height,
            "full_text": self.full_text,
            "word_count": len(self.words),
            "words": [w.to_dict() for w in self.words],
            "lines": [line.to_dict() for line in self.lines],
            "average_confidence": self.average_confidence,
            "processing_time_sec": self.processing_time_sec,
            "blur_score": self.blur_score,
            "is_blurry": self.is_blurry,
            "skew_angle_deg": self.skew_angle_deg,
            "deskewed": self.deskewed,
            "enhanced": self.enhanced,
        }


@dataclass
class DocumentOCRResult:
    """Aggregated OCR output across all pages of an uploaded document."""

    filename: str
    file_type: str
    page_count: int
    pages: list[PageOCRResult]
    full_text: str
    average_confidence: float
    total_processing_time_sec: float
    pages_per_minute: float
    languages_used: str
    requested_languages: str = "eng"
    language_fallback_used: bool = False
    fallback_notice: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "filename": self.filename,
            "file_type": self.file_type,
            "page_count": self.page_count,
            "pages": [p.to_dict() for p in self.pages],
            "full_text": self.full_text,
            "average_confidence": self.average_confidence,
            "total_processing_time_sec": self.total_processing_time_sec,
            "pages_per_minute": self.pages_per_minute,
            "languages_used": self.languages_used,
            "requested_languages": self.requested_languages,
            "language_fallback_used": self.language_fallback_used,
            "fallback_notice": self.fallback_notice,
        }


def resolve_tesseract_cmd() -> str:
    """Find the Tesseract executable and configure pytesseract."""
    candidates = [
        shutil.which("tesseract"),
        "/opt/homebrew/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/usr/bin/tesseract",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return candidate
    raise OCREngineError(
        "Tesseract OCR binary was not found. Install it with 'brew install tesseract'."
    )


def get_available_ocr_languages() -> list[str]:
    """Return installed Tesseract language codes (e.g. ['eng', 'osd'])."""
    resolve_tesseract_cmd()
    try:
        return sorted(pytesseract.get_languages(config=""))
    except Exception as exc:
        raise OCREngineError(f"Failed to query Tesseract languages: {exc}") from exc


def resolve_ocr_languages_with_status(
    requested_languages: str = "eng",
) -> tuple[str, bool, list[str], Optional[str]]:
    """Resolve requested Tesseract languages and report whether fallback occurred."""
    available = set(get_available_ocr_languages())
    raw_req = (requested_languages or "eng").strip()
    if raw_req.lower() == "auto":
        resolved = "eng+tel" if ("eng" in available and "tel" in available) else "eng"
        if resolved not in available and "eng" not in available:
            raise OCREngineError("No usable Tesseract language packs (such as 'eng') found.")
        return resolved, False, [], None

    parts = [part.strip() for part in raw_req.split("+") if part.strip()]
    valid_parts = [part for part in parts if part in available]
    missing_parts = [part for part in parts if part not in available]

    if missing_parts:
        logger.warning(
            "Requested OCR language(s) %s not installed; available=%s",
            ",".join(missing_parts),
            ",".join(sorted(available)),
        )

    if valid_parts:
        resolved = "+".join(valid_parts)
        fallback_used = bool(missing_parts)
        notice = (
            f"Requested OCR language pack(s) {', '.join(missing_parts)} not installed; "
            f"fell back to '{resolved}'. Non-English text may require human review."
            if fallback_used
            else None
        )
        return resolved, fallback_used, missing_parts, notice
    if "eng" in available:
        notice = (
            f"Requested OCR language pack(s) {', '.join(missing_parts or [raw_req])} not installed; "
            "fell back to 'eng'. Non-English text requires human review."
        )
        return "eng", True, missing_parts or [raw_req], notice
    raise OCREngineError("No usable Tesseract language packs (such as 'eng') found.")


def resolve_ocr_languages(requested_languages: str = "eng") -> str:
    """Validate requested Tesseract languages and fall back safely if needed."""
    resolved, _, _, _ = resolve_ocr_languages_with_status(requested_languages)
    return resolved


def validate_file_input(
    filename: str,
    file_bytes: bytes,
    max_file_size_bytes: int = 10 * 1024 * 1024,
    allowed_extensions: tuple[str, ...] = ("jpg", "jpeg", "png", "pdf"),
) -> str:
    """Validate file extension, non-empty content, and maximum byte size."""
    clean_name = Path(filename).name
    ext = Path(clean_name).suffix.lower().lstrip(".")
    if ext not in allowed_extensions:
        raise DocumentReadError(
            f"Unsupported file type '.{ext}'. Allowed: {', '.join(allowed_extensions)}"
        )
    if not file_bytes:
        raise DocumentReadError(f"Uploaded file '{clean_name}' is empty.")
    if len(file_bytes) > max_file_size_bytes:
        max_mb = max_file_size_bytes / (1024 * 1024)
        raise DocumentReadError(
            f"File '{clean_name}' exceeds maximum allowed size of {max_mb:.1f} MB."
        )
    return ext


def load_pdf_pages(
    pdf_bytes: bytes, dpi: int = 200, max_pages: int = 20
) -> list[np.ndarray]:
    """Render PDF pages into BGR NumPy arrays using pypdfium2."""
    if not pdf_bytes:
        raise DocumentReadError("PDF content is empty.")

    try:
        pdf_doc = pdfium.PdfDocument(pdf_bytes)
    except Exception as exc:
        raise DocumentReadError(f"Could not open PDF document: {exc}") from exc

    try:
        total_pages = len(pdf_doc)
        if total_pages == 0:
            raise DocumentReadError("PDF document contains 0 pages.")
        if total_pages > max_pages:
            raise DocumentReadError(
                f"PDF has {total_pages} pages, exceeding demo limit of {max_pages} pages."
            )

        scale = dpi / 72.0
        pages_bgr: list[np.ndarray] = []
        for idx in range(total_pages):
            page = pdf_doc[idx]
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil().convert("RGB")
            rgb_array = np.array(pil_image)
            bgr_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
            pages_bgr.append(bgr_array)
            page.close()
        return pages_bgr
    finally:
        pdf_doc.close()


def _scale_bbox(
    left: int,
    top: int,
    width: int,
    height: int,
    scale_factor: float,
    max_width: int,
    max_height: int,
) -> BoundingBox:
    """Convert OCR image coordinates back to preview_image coordinates."""
    inv_scale = 1.0 / scale_factor if scale_factor > 0 else 1.0
    x = max(0, min(max_width - 1, int(round(left * inv_scale))))
    y = max(0, min(max_height - 1, int(round(top * inv_scale))))
    w = max(1, min(max_width - x, int(round(width * inv_scale))))
    h = max(1, min(max_height - y, int(round(height * inv_scale))))
    return BoundingBox(x=x, y=y, width=w, height=h)


def _group_words_into_lines(words: list[OCRWord]) -> list[OCRLine]:
    """Group OCR words by (block, paragraph, line) into ordered OCRLine objects."""
    grouped: dict[tuple[int, int, int], list[OCRWord]] = {}
    for word in words:
        key = (word.block_num, word.par_num, word.line_num)
        grouped.setdefault(key, []).append(word)

    lines: list[OCRLine] = []
    for line_words in grouped.values():
        line_words_sorted = sorted(line_words, key=lambda w: (w.bbox.x, w.word_num))
        text = " ".join(w.text for w in line_words_sorted)
        avg_conf = round(
            sum(w.confidence for w in line_words_sorted) / len(line_words_sorted), 4
        )
        min_x = min(w.bbox.x for w in line_words_sorted)
        min_y = min(w.bbox.y for w in line_words_sorted)
        max_x = max(w.bbox.x + w.bbox.width for w in line_words_sorted)
        max_y = max(w.bbox.y + w.bbox.height for w in line_words_sorted)
        lines.append(
            OCRLine(
                text=text,
                confidence=avg_conf,
                bbox=BoundingBox(
                    x=min_x, y=min_y, width=max_x - min_x, height=max_y - min_y
                ),
                words=line_words_sorted,
            )
        )
    return lines


def run_ocr_on_image(
    image_bgr: np.ndarray,
    page_number: int = 1,
    languages: str = "eng",
    enable_advanced_preprocessing: bool = True,
    tesseract_config: str = "--oem 3 --psm 6",
) -> PageOCRResult:
    """Preprocess a single page image and extract real OCR words and confidences."""
    resolve_tesseract_cmd()
    resolved_langs = resolve_ocr_languages(languages)

    start_time = time.perf_counter()
    prep = preprocess_image(
        image_bgr, enable_advanced=enable_advanced_preprocessing
    )

    try:
        raw_data = pytesseract.image_to_data(
            prep.ocr_image,
            lang=resolved_langs,
            config=tesseract_config,
            output_type=pytesseract.Output.DICT,
        )
    except Exception as exc:
        raise OCREngineError(f"Tesseract OCR execution failed: {exc}") from exc

    preview_h, preview_w = prep.preview_image.shape[:2]
    words: list[OCRWord] = []
    total_items = len(raw_data.get("text", []))

    for i in range(total_items):
        word_text = str(raw_data["text"][i]).strip()
        if not word_text:
            continue

        try:
            raw_conf = float(raw_data["conf"][i])
        except (TypeError, ValueError):
            continue
        if raw_conf < 0:
            continue

        normalized_conf = round(max(0.0, min(1.0, raw_conf / 100.0)), 4)
        bbox = _scale_bbox(
            left=int(raw_data["left"][i]),
            top=int(raw_data["top"][i]),
            width=int(raw_data["width"][i]),
            height=int(raw_data["height"][i]),
            scale_factor=prep.scale_factor,
            max_width=preview_w,
            max_height=preview_h,
        )
        words.append(
            OCRWord(
                text=word_text,
                confidence=normalized_conf,
                bbox=bbox,
                block_num=int(raw_data["block_num"][i]),
                par_num=int(raw_data["par_num"][i]),
                line_num=int(raw_data["line_num"][i]),
                word_num=int(raw_data["word_num"][i]),
            )
        )

    lines = _group_words_into_lines(words)
    full_text = "\n".join(line.text for line in lines)
    avg_confidence = (
        round(sum(w.confidence for w in words) / len(words), 4) if words else 0.0
    )
    elapsed_sec = round(time.perf_counter() - start_time, 4)

    logger.info(
        "OCR page=%d words=%d avg_conf=%.3f elapsed=%.3fs deskewed=%s blurry=%s",
        page_number,
        len(words),
        avg_confidence,
        elapsed_sec,
        prep.deskewed,
        prep.is_blurry,
    )

    return PageOCRResult(
        page_number=page_number,
        width=preview_w,
        height=preview_h,
        full_text=full_text,
        words=words,
        lines=lines,
        average_confidence=avg_confidence,
        processing_time_sec=elapsed_sec,
        blur_score=prep.blur_score,
        is_blurry=prep.is_blurry,
        skew_angle_deg=prep.skew_angle_deg,
        deskewed=prep.deskewed,
        enhanced=prep.enhanced,
        preview_image=prep.preview_image,
    )


def process_document_bytes(
    file_bytes: bytes,
    filename: str,
    languages: str = "eng",
    enable_advanced_preprocessing: bool = True,
    max_file_size_bytes: int = 10 * 1024 * 1024,
    allowed_extensions: tuple[str, ...] = ("jpg", "jpeg", "png", "pdf"),
) -> DocumentOCRResult:
    """Validate and run OCR across all pages of an uploaded image or PDF."""
    ext = validate_file_input(
        filename=filename,
        file_bytes=file_bytes,
        max_file_size_bytes=max_file_size_bytes,
        allowed_extensions=allowed_extensions,
    )
    resolved_langs, fallback_used, _missing_langs, fallback_notice = (
        resolve_ocr_languages_with_status(languages)
    )

    doc_start = time.perf_counter()
    if ext == "pdf":
        page_images = load_pdf_pages(file_bytes)
    else:
        try:
            page_images = [load_image_from_bytes(file_bytes, filename=filename)]
        except ImageLoadError as exc:
            raise DocumentReadError(str(exc)) from exc

    pages: list[PageOCRResult] = []
    for idx, page_bgr in enumerate(page_images, start=1):
        page_result = run_ocr_on_image(
            page_bgr,
            page_number=idx,
            languages=resolved_langs,
            enable_advanced_preprocessing=enable_advanced_preprocessing,
        )
        pages.append(page_result)

    total_time = round(time.perf_counter() - doc_start, 4)
    pages_per_min = round((len(pages) / total_time) * 60.0, 2) if total_time > 0 else 0.0

    all_words = [w for page in pages for w in page.words]
    doc_avg_conf = (
        round(sum(w.confidence for w in all_words) / len(all_words), 4)
        if all_words
        else 0.0
    )
    combined_text = "\n\n".join(page.full_text for page in pages if page.full_text)

    return DocumentOCRResult(
        filename=Path(filename).name,
        file_type=ext,
        page_count=len(pages),
        pages=pages,
        full_text=combined_text,
        average_confidence=doc_avg_conf,
        total_processing_time_sec=total_time,
        pages_per_minute=pages_per_min,
        languages_used=resolved_langs,
        requested_languages=languages,
        language_fallback_used=fallback_used,
        fallback_notice=fallback_notice,
    )


def process_document_file(
    file_path: str | Path,
    languages: str = "eng",
    enable_advanced_preprocessing: bool = True,
    max_file_size_bytes: int = 10 * 1024 * 1024,
    allowed_extensions: tuple[str, ...] = ("jpg", "jpeg", "png", "pdf"),
) -> DocumentOCRResult:
    """Read a document from disk and run OCR on all pages."""
    path = Path(file_path)
    if not path.is_file():
        raise DocumentReadError(f"Document file not found: {path.name}")

    return process_document_bytes(
        file_bytes=path.read_bytes(),
        filename=path.name,
        languages=languages,
        enable_advanced_preprocessing=enable_advanced_preprocessing,
        max_file_size_bytes=max_file_size_bytes,
        allowed_extensions=allowed_extensions,
    )
