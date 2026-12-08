"""Phase 4 tests for configurable KYC validation rules."""

from datetime import date
import io

from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.extraction import extract_document_info
from src.ocr_engine import process_document_bytes, process_document_file
from src.validation import (
    validate_and_route_document,
    validate_date,
    validate_fields,
    validate_id_number,
)

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def _extract_from_lines(title: str, lines: list[str]) -> dict:
    pil_img = render_document_image(title=title, lines=lines)
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    ocr_res = process_document_bytes(buf.getvalue(), filename="synthetic_test.png")
    return extract_document_info(ocr_res)


def test_valid_synthetic_documents_pass_validation() -> None:
    for filename, expected_type in [
        ("sample_form.png", "form"),
        ("sample_receipt.png", "receipt"),
        ("sample_id_card.png", "id_card"),
        ("sample_letter.png", "letter"),
    ]:
        ocr_res = process_document_file(SAMPLE_DIR / filename)
        extracted = extract_document_info(ocr_res)
        validated = validate_and_route_document(extracted)

        assert validated["document_type"] == expected_type
        assert validated["document_status"] == "auto_approved"
        assert validated["review_required"] is False
        assert validated["invalid_fields"] == []
        assert validated["missing_mandatory_fields"] == []


def test_missing_mandatory_fields_on_form() -> None:
    extracted = _extract_from_lines(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-1002",
            "Full Name: Aarav Sharma",
            "Date: 2026-12-08",
            "Signature: Aarav Sharma",
        ],
    )
    validated = validate_and_route_document(extracted)

    assert validated["document_type"] == "form"
    assert validated["document_status"] == "manual_review"
    assert validated["review_required"] is True
    assert set(validated["missing_mandatory_fields"]) == {"id_number", "address"}


def test_invalid_calendar_and_future_dob_dates() -> None:
    ok_leap, _, norm_leap = validate_date("2024-02-29")
    assert ok_leap is True
    assert norm_leap == "2024-02-29"

    ok_bad_cal, errs_bad_cal, _ = validate_date("2026-02-30")
    assert ok_bad_cal is False
    assert errs_bad_cal

    ok_bad_fmt, errs_bad_fmt, _ = validate_date("not-a-date")
    assert ok_bad_fmt is False
    assert errs_bad_fmt

    ok_future_dob, errs_future, _ = validate_date(
        "2030-01-15", matched_label="Date of Birth", reference_today=date(2026, 12, 8)
    )
    assert ok_future_dob is False
    assert "future" in errs_future[0].lower()


def test_invalid_date_in_end_to_end_ocr_document() -> None:
    extracted = _extract_from_lines(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-2001",
            "Full Name: Meera Nair",
            "Date: 31/04/2026",
            "ID Number: KYC-104829",
            "Address: 42 MG Road, Bengaluru 560001",
        ],
    )
    validated = validate_and_route_document(extracted)

    assert validated["document_status"] == "manual_review"
    assert "date" in validated["invalid_fields"]
    assert validated["fields"]["date"]["validation_status"] == "invalid"


def test_configurable_demo_id_format_rules() -> None:
    ok_default, _, norm = validate_id_number("KYC-104829")
    assert ok_default is True
    assert norm == "KYC-104829"

    ok_bad, errs_bad, _ = validate_id_number("12-BAD")
    assert ok_bad is False
    assert errs_bad

    # Custom demo rule override
    ok_custom, _, norm_custom = validate_id_number(
        "TEST99", demo_id_regex=r"^TEST[0-9]{2}$"
    )
    assert ok_custom is True
    assert norm_custom == "TEST99"

    extracted = _extract_from_lines(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-2002",
            "Full Name: Kiran Rao",
            "Date: 2026-12-08",
            "ID Number: 99-BAD",
            "Address: 18 Park Street, Pune 411001",
        ],
    )
    validated = validate_and_route_document(extracted)
    assert validated["document_status"] == "manual_review"
    assert "id_number" in validated["invalid_fields"]


def test_different_document_type_mandatory_requirements() -> None:
    # A receipt without id_number or name should still validate if date + address pass.
    receipt_like = {
        "document_type": "receipt",
        "classification_confidence": 0.9,
        "classification_is_ambiguous": False,
        "fields": {
            "name": {"value": None, "confidence": None, "bbox": None, "status": "missing"},
            "date": {"value": "2026-12-08", "confidence": 0.92, "bbox": [10, 10, 80, 30], "status": "extracted"},
            "id_number": {"value": None, "confidence": None, "bbox": None, "status": "missing"},
            "address": {"value": "18 Park Street, Pune 411001", "confidence": 0.91, "bbox": [10, 40, 200, 60], "status": "extracted"},
        },
    }
    validated_receipt = validate_and_route_document(receipt_like)
    assert validated_receipt["document_status"] == "auto_approved"
    assert validated_receipt["fields"]["id_number"]["validation_status"] == "optional_missing"
    assert validated_receipt["fields"]["name"]["validation_status"] == "optional_missing"

    # Custom rule override making name mandatory even for receipts.
    validated_custom = validate_and_route_document(
        receipt_like,
        required_fields_by_type={"receipt": ("name", "date", "address")},
    )
    assert validated_custom["document_status"] == "manual_review"
    assert "name" in validated_custom["missing_mandatory_fields"]


def test_cross_field_consistency_check() -> None:
    inconsistent = {
        "document_type": "form",
        "classification_confidence": 0.9,
        "classification_is_ambiguous": False,
        "fields": {
            "name": {"value": "KYC-104829", "confidence": 0.95, "bbox": [0, 0, 10, 10], "status": "extracted"},
            "date": {"value": "2026-12-08", "confidence": 0.95, "bbox": [0, 0, 10, 10], "status": "extracted"},
            "id_number": {"value": "KYC-104829", "confidence": 0.95, "bbox": [0, 0, 10, 10], "status": "extracted"},
            "address": {"value": "42 MG Road, Bengaluru", "confidence": 0.95, "bbox": [0, 0, 10, 10], "status": "extracted"},
        },
    }
    _, cross_errors = validate_fields(inconsistent)
    assert any("identical" in err.lower() for err in cross_errors)
    routed = validate_and_route_document(inconsistent)
    assert routed["document_status"] == "manual_review"
