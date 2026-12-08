"""Phase 4 tests for confidence thresholds and document routing decisions."""

import io

from PIL import Image

from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.extraction import extract_document_info
from src.ocr_engine import process_document_bytes, process_document_file
from src.validation import (
    evaluate_confidence_and_routing,
    validate_and_route_document,
)

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def test_auto_approval_on_clean_synthetic_form_with_default_threshold() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_form.png")
    extracted = extract_document_info(ocr_res)
    routed = validate_and_route_document(extracted, confidence_threshold=0.75)

    assert routed["document_status"] == "auto_approved"
    assert routed["review_required"] is False
    assert routed["low_confidence_fields"] == []
    assert routed["fields_requiring_review"] == []
    assert "demo" in routed["demo_disclaimer"].lower()


def test_strict_confidence_threshold_routes_to_manual_review_not_rejected() -> None:
    # Use real OCR-derived confidences from sample_form.png (~0.92-0.96),
    # then set threshold to 0.99 to verify low-confidence routing behavior.
    ocr_res = process_document_file(SAMPLE_DIR / "sample_form.png")
    extracted = extract_document_info(ocr_res)
    routed = validate_and_route_document(extracted, confidence_threshold=0.99)

    assert routed["document_status"] == "manual_review"
    assert routed["review_required"] is True
    assert len(routed["low_confidence_fields"]) >= 1
    assert len(routed["fields_requiring_review"]) >= 1
    # Never reject simply because OCR confidence is below threshold.
    assert routed["document_status"] != "rejected"


def test_low_confidence_required_field_triggers_manual_review() -> None:
    extraction = {
        "document_type": "id_card",
        "classification_confidence": 0.92,
        "classification_is_ambiguous": False,
        "fields": {
            "name": {"value": "Kiran Rao", "confidence": 0.94, "bbox": [10, 10, 90, 30], "status": "extracted"},
            "date": {"value": "14/05/1992", "confidence": 0.91, "bbox": [10, 40, 90, 60], "status": "extracted"},
            "id_number": {"value": "DEMO-552190", "confidence": 0.62, "bbox": [10, 70, 120, 90], "status": "extracted"},
            "address": {"value": None, "confidence": None, "bbox": None, "status": "missing"},
        },
    }
    routed = validate_and_route_document(extraction, confidence_threshold=0.75)

    assert routed["document_status"] == "manual_review"
    assert routed["low_confidence_fields"] == ["id_number"]
    assert routed["fields_requiring_review"] == ["id_number"]
    assert routed["fields"]["id_number"]["confidence_status"] == "low"
    assert routed["fields"]["id_number"]["requires_review"] is True


def test_ambiguous_field_triggers_manual_review_via_real_ocr() -> None:
    pil_img = render_document_image(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-3011",
            "Full Name: Neha Gupta",
            "Date: 2026-01-10",
            "Date of Birth: 1994-07-22",
            "ID Number: KYC-111222",
            "Address: 42 MG Road, Bengaluru 560001",
        ],
    )
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    ocr_res = process_document_bytes(buf.getvalue(), filename="ambiguous.png")
    extracted = extract_document_info(ocr_res)
    routed = validate_and_route_document(extracted)

    assert routed["document_status"] == "manual_review"
    assert "date" in routed["ambiguous_fields"]
    assert "date" in routed["fields_requiring_review"]
    assert routed["fields"]["date"]["validation_status"] == "ambiguous"


def test_rejected_only_for_unreadable_or_unsupported_input() -> None:
    # Blank white image yields 0 OCR text -> rejected.
    blank_img = Image.new("RGB", (800, 400), color="white")
    buf = io.BytesIO()
    blank_img.save(buf, format="PNG")
    ocr_res = process_document_bytes(buf.getvalue(), filename="blank.png")
    extracted = extract_document_info(ocr_res)
    routed = validate_and_route_document(extracted)

    assert routed["document_status"] == "rejected"
    assert routed["review_required"] is False

    # Explicit unsupported/unreadable rejection helper path.
    explicit_reject = evaluate_confidence_and_routing(
        extraction_result={"document_type": "unknown", "fields": {}},
        rule_results={},
        cross_field_errors=[],
        is_unsupported_or_unreadable=True,
        rejection_reason="Unsupported file extension '.txt'.",
    )
    assert explicit_reject["document_status"] == "rejected"
    assert "Unsupported" in explicit_reject["reasons"][0]
