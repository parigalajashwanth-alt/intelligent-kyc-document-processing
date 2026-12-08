"""Phase 3 tests for OCR-backed structured field extraction."""

import io

from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.extraction import extract_document_info
from src.ocr_engine import process_document_bytes, process_document_file

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def _ocr_from_synthetic_lines(title: str, lines: list[str], filename: str = "test.png"):
    """Render a synthetic image in memory and run real Phase 2 OCR on it."""
    pil_img = render_document_image(title=title, lines=lines)
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return process_document_bytes(buf.getvalue(), filename=filename)


def _assert_valid_extracted_field(field_dict: dict, expected_substring: str) -> None:
    assert field_dict["status"] == "extracted"
    assert field_dict["value"] is not None
    assert expected_substring in field_dict["value"]
    assert 0.0 < field_dict["confidence"] <= 1.0
    bbox = field_dict["bbox"]
    assert isinstance(bbox, list) and len(bbox) == 4
    x1, y1, x2, y2 = bbox
    assert x2 > x1 and y2 > y1


def test_extract_fields_from_synthetic_form() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_form.png")
    info = extract_document_info(ocr_res)

    assert info["document_type"] == "form"
    fields = info["fields"]
    _assert_valid_extracted_field(fields["name"], "Aarav Sharma")
    _assert_valid_extracted_field(fields["date"], "2026-12-08")
    _assert_valid_extracted_field(fields["id_number"], "KYC-104829")
    _assert_valid_extracted_field(fields["address"], "42 MG Road")
    assert "Bengaluru 560001" in fields["address"]["value"]


def test_extract_fields_from_synthetic_receipt_ignores_receipt_no() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_receipt.png")
    info = extract_document_info(ocr_res)

    assert info["document_type"] == "receipt"
    fields = info["fields"]
    _assert_valid_extracted_field(fields["name"], "Meera Nair")
    _assert_valid_extracted_field(fields["date"], "15-08-2025")
    _assert_valid_extracted_field(fields["address"], "18 Park Street, Pune 411001")
    assert "Office Supplies" not in fields["address"]["value"]
    # Receipt number RCP-90124 must not be confused with an identity number.
    assert fields["id_number"]["status"] == "missing"
    assert fields["id_number"]["value"] is None


def test_extract_fields_from_synthetic_id_card() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_id_card.png")
    info = extract_document_info(ocr_res)

    assert info["document_type"] == "id_card"
    fields = info["fields"]
    _assert_valid_extracted_field(fields["name"], "Kiran Rao")
    _assert_valid_extracted_field(fields["date"], "14/05/1992")
    _assert_valid_extracted_field(fields["id_number"], "DEMO-552190")
    _assert_valid_extracted_field(fields["address"], "74 Lake View Colony")


def test_extract_fields_from_synthetic_letter() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_letter.png")
    info = extract_document_info(ocr_res)

    assert info["document_type"] == "letter"
    fields = info["fields"]
    _assert_valid_extracted_field(fields["name"], "Rohan Verma")
    _assert_valid_extracted_field(fields["date"], "08 Dec 2026")
    _assert_valid_extracted_field(fields["id_number"], "KYC-778210")
    _assert_valid_extracted_field(fields["address"], "109 Cedar Avenue")


def test_extract_label_variations() -> None:
    ocr_res = _ocr_from_synthetic_lines(
        title="DEMO KYC FORM",
        lines=[
            "Applicant Name - Priya Reddy",
            "DOB: 03-11-1995",
            "Identity No: DEMO-334455",
            "Residential Address: 99 Riverfront Road, Vizag 530001",
        ],
    )
    info = extract_document_info(ocr_res)
    fields = info["fields"]

    _assert_valid_extracted_field(fields["name"], "Priya Reddy")
    _assert_valid_extracted_field(fields["date"], "03-11-1995")
    _assert_valid_extracted_field(fields["id_number"], "DEMO-334455")
    _assert_valid_extracted_field(fields["address"], "99 Riverfront Road")


def test_missing_fields_handling() -> None:
    ocr_res = _ocr_from_synthetic_lines(
        title="PARTIAL KYC FORM",
        lines=[
            "Application Form",
            "Full Name: Vikram Patel",
            "Date: 2026-10-12",
            "Signature: Vikram Patel",
        ],
    )
    info = extract_document_info(ocr_res)
    fields = info["fields"]

    _assert_valid_extracted_field(fields["name"], "Vikram Patel")
    _assert_valid_extracted_field(fields["date"], "2026-10-12")
    assert fields["id_number"]["status"] == "missing"
    assert fields["id_number"]["value"] is None
    assert fields["address"]["status"] == "missing"
    assert fields["address"]["value"] is None


def test_ambiguous_fields_detected_explicitly() -> None:
    ocr_res = _ocr_from_synthetic_lines(
        title="AMBIGUOUS DEMO FORM",
        lines=[
            "Application Form",
            "Full Name: Neha Gupta",
            "Date: 2026-01-10",
            "Date of Birth: 1994-07-22",
            "ID Number: KYC-111222",
            "Identity No: DEMO-888999",
        ],
    )
    info = extract_document_info(ocr_res)
    fields = info["fields"]

    assert fields["date"]["status"] == "ambiguous"
    assert fields["date"]["value"] is None
    assert len(fields["date"]["candidates"]) == 2

    assert fields["id_number"]["status"] == "ambiguous"
    assert fields["id_number"]["value"] is None
    assert len(fields["id_number"]["candidates"]) == 2


def test_unrecognized_document_handled_safely() -> None:
    ocr_res = _ocr_from_synthetic_lines(
        title="WEATHER SUMMARY",
        lines=[
            "Clear morning skies across the valley.",
            "Light breeze expected through the afternoon.",
        ],
    )
    info = extract_document_info(ocr_res)

    assert info["document_type"] == "unknown"
    for key in ("name", "date", "id_number", "address"):
        assert info["fields"][key]["status"] == "missing"
        assert info["fields"][key]["value"] is None
