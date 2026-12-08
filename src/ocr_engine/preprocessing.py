"""OpenCV image loading, quality checks, and preprocessing for KYC documents."""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np


class ImageLoadError(ValueError):
    """Raised when an image file cannot be read or decoded."""


@dataclass(frozen=True)
class PreprocessResult:
    """Output of the preprocessing pipeline for a single document page."""

    ocr_image: np.ndarray
    preview_image: np.ndarray
    scale_factor: float
    blur_score: float
    is_blurry: bool
    skew_angle_deg: float
    deskewed: bool
    enhanced: bool


def load_image_from_path(image_path: str | Path) -> np.ndarray:
    """Load an image from disk as a BGR NumPy array."""
    path = Path(image_path)
    if not path.is_file():
        raise ImageLoadError(f"Image file does not exist: {path.name}")

    raw_bytes = path.read_bytes()
    if not raw_bytes:
        raise ImageLoadError(f"Image file is empty: {path.name}")

    return load_image_from_bytes(raw_bytes, filename=path.name)


def load_image_from_bytes(image_bytes: bytes, filename: str = "upload") -> np.ndarray:
    """Decode raw image bytes into a BGR NumPy array."""
    if not image_bytes:
        raise ImageLoadError(f"Empty image bytes for {filename}")

    buffer = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise ImageLoadError(f"Could not decode image file: {filename}")
    return image


def compute_blur_score(gray_image: np.ndarray) -> float:
    """Compute focus sharpness using the variance of the Laplacian operator.

    Higher values indicate sharper images; values below ~80 often look blurry.
    """
    laplacian = cv2.Laplacian(gray_image, cv2.CV_64F)
    return float(laplacian.var())


def estimate_skew_angle(gray_image: np.ndarray) -> float:
    """Estimate document tilt angle in degrees using foreground text contours."""
    h, w = gray_image.shape[:2]
    max_dim = max(h, w)
    if max_dim > 800:
        scale = 800.0 / float(max_dim)
        sample_gray = cv2.resize(
            gray_image,
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        sample_gray = gray_image

    inverted = cv2.bitwise_not(sample_gray)
    _, thresh = cv2.threshold(
        inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
    )
    coords = np.column_stack(np.where(thresh > 0))
    if len(coords) < 50:
        return 0.0

    # cv2.minAreaRect expects (x, y) coordinates; np.where returns (row, col).
    points = coords[:, ::-1].astype(np.float32)
    angle = float(cv2.minAreaRect(points)[-1])

    if angle < -45.0:
        angle = -(90.0 + angle)
    elif angle > 45.0:
        angle = 90.0 - angle
    else:
        angle = -angle

    # Ignore negligible angles or 90-degree orientation artifacts.
    if abs(angle) < 0.5 or abs(angle) > 15.0:
        return 0.0
    return round(angle, 2)


def rotate_image(image: np.ndarray, angle_deg: float) -> np.ndarray:
    """Rotate an image around its center by angle_deg while preserving borders."""
    if abs(angle_deg) < 0.1:
        return image
    height, width = image.shape[:2]
    center = (width / 2.0, height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def enhance_contrast_and_sharpness(
    gray_image: np.ndarray, apply_sharpen: bool = False
) -> np.ndarray:
    """Apply CLAHE contrast normalization and optional unsharp masking."""
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray_image)
    if apply_sharpen:
        blurred = cv2.GaussianBlur(enhanced, (0, 0), sigmaX=1.2)
        enhanced = cv2.addWeighted(enhanced, 1.4, blurred, -0.4, 0)
    return enhanced


def preprocess_image(
    image_bgr: np.ndarray,
    enable_advanced: bool = True,
    blur_threshold: float = 80.0,
    min_width: int = 1200,
    max_width: int = 2400,
) -> PreprocessResult:
    """Prepare a BGR document page for Tesseract OCR.

    Steps:
    1. Measure blur score on grayscale image.
    2. Optionally deskew tilted pages (keeps preview aligned with OCR coordinates).
    3. Upscale small images (e.g., ID cards) or downscale oversized scans.
    4. Optionally enhance low-contrast or blurry scans, then denoise mildly.
    """
    if image_bgr is None or image_bgr.size == 0:
        raise ImageLoadError("Cannot preprocess an empty image.")

    preview = image_bgr.copy()
    gray = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY)
    blur_score = round(compute_blur_score(gray), 2)
    is_blurry = blur_score < blur_threshold

    skew_angle = 0.0
    deskewed = False
    if enable_advanced:
        skew_angle = estimate_skew_angle(gray)
        if abs(skew_angle) >= 0.5:
            preview = rotate_image(preview, -skew_angle)
            gray = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY)
            deskewed = True

    height, width = gray.shape[:2]
    scale_factor = 1.0
    if width < min_width:
        scale_factor = min(2.5, min_width / float(width))
    elif width > max_width:
        scale_factor = max_width / float(width)

    if abs(scale_factor - 1.0) > 0.01:
        interpolation = (
            cv2.INTER_CUBIC if scale_factor > 1.0 else cv2.INTER_AREA
        )
        new_size = (int(round(width * scale_factor)), int(round(height * scale_factor)))
        ocr_gray = cv2.resize(gray, new_size, interpolation=interpolation)
    else:
        ocr_gray = gray.copy()

    enhanced = False
    if enable_advanced:
        contrast_std = float(np.std(ocr_gray))
        if is_blurry or contrast_std < 45.0:
            ocr_gray = enhance_contrast_and_sharpness(
                ocr_gray, apply_sharpen=is_blurry
            )
            enhanced = True

    # Light denoising preserves crisp characters for Tesseract LSTM.
    ocr_ready = cv2.GaussianBlur(ocr_gray, (3, 3), 0)

    return PreprocessResult(
        ocr_image=ocr_ready,
        preview_image=preview,
        scale_factor=scale_factor,
        blur_score=blur_score,
        is_blurry=is_blurry,
        skew_angle_deg=skew_angle,
        deskewed=deskewed,
        enhanced=enhanced,
    )
