"""Regression tests for synthetic Aadhaar-style ID cards, bilingual labels, and preview redaction."""

import io
import logging
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.main import create_app
from app.review import draw_field_bounding_boxes, redact_sensitive_regions
from datasets.generate_synthetic_data import render_document_image
from src.extraction import classify_text, extract_document_info
from src.ocr_engine import (
    BoundingBox,
    DocumentOCRResult,
    OCRLine,
    OCRWord,
    PageOCRResult,
    process_document_bytes,
)
from src.security import SensitiveDataFilter, hash_password, mask_id_number, mask_text_for_logs
from src.validation import validate_and_route_document


def _make_synthetic_aadhaar_style_png(
    lines: list[str] | None = None,
    title: str = "FICTIONAL UNIQUE IDENTIFICATION DEMO",
) -> bytes:
    if lines is None:
        lines = [
            "Government of Fictionia",
            "Kiran Kumar",
            "DOB: 14/05/1992",
            "Male",
            "Address: S/O Venkat Rao",
            "14 Temple Road, Kurnool 518001",
            "9012 3456 7890",
            "VID: 9100 2200 3300 4400",
        ]
    img = render_document_image(title=title, lines=lines, size=(1150, 760))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_aadhaar_style_synthetic_card_classification_and_extraction_via_ocr() -> None:
    png_bytes = _make_synthetic_aadhaar_style_png()
    ocr_res = process_document_bytes(png_bytes, filename="synthetic_aadhaar_card.png")
    extracted = extract_document_info(ocr_res)

    assert extracted["document_type"] == "id_card"
    assert extracted["classification_confidence"] >= 0.65

    fields = extracted["fields"]
    assert fields["name"]["status"] == "extracted"
    assert "Kiran Kumar" in fields["name"]["value"]
    assert fields["date"]["status"] == "extracted"
    assert fields["date"]["value"] == "14/05/1992"
    assert fields["id_number"]["status"] == "extracted"
    assert fields["id_number"]["value"] == "9012 3456 7890"
    assert fields["address"]["status"] == "extracted"
    assert "Kurnool" in fields["address"]["value"]

    for fname in ("name", "date", "id_number", "address"):
        assert 0.0 < fields[fname]["confidence"] <= 1.0
        bbox = fields[fname]["bbox"]
        assert isinstance(bbox, list) and len(bbox) == 4
        assert bbox[2] > bbox[0] and bbox[3] > bbox[1]

    # Both 12-digit ID and 16-digit VID must be captured for preview redaction.
    masked_labels = {reg["masked_value"] for reg in extracted["sensitive_bboxes"]}
    assert "**** **** 7890" in masked_labels
    assert "**** **** 4400" in masked_labels or "**** **** **** 4400" in masked_labels

    validated = validate_and_route_document(extracted)
    assert validated["document_status"] == "auto_approved"


def test_bilingual_english_telugu_aadhaar_style_and_yob_manual_review() -> None:
    def _line(text: str, y: int, conf: float = 0.90) -> OCRLine:
        words = []
        x = 40
        for idx, tok in enumerate(text.split(), start=1):
            w = max(18, len(tok) * 12)
            words.append(
                OCRWord(
                    text=tok,
                    confidence=conf,
                    bbox=BoundingBox(x=x, y=y, width=w, height=22),
                    block_num=1,
                    par_num=1,
                    line_num=y,
                    word_num=idx,
                )
            )
            x += w + 8
        return OCRLine(
            text=text,
            confidence=conf,
            bbox=BoundingBox(x=40, y=y, width=x - 40, height=22),
            words=words,
        )

    lines = [
        _line("భారత ప్రభుత్వం · FICTIONAL ID CARD", 30, 0.92),
        _line("పేరు / Name: సీతారామ్ రాజు", 80, 0.91),
        _line("పుట్టిన సంవత్సరం / Year of Birth: 1991", 130, 0.89),
        _line("Gender: Male / పురుషుడు", 180, 0.90),
        _line("ఆధార్ సంఖ్య / UID: 9345 6789 0123", 230, 0.93),
        _line("చిరునామా / Address: S/O నరసింహ రాజు", 280, 0.88),
        _line("22 మెయిన్ రోడ్, వరంగల్ 506002", 320, 0.89),
    ]
    page = PageOCRResult(
        page_number=1,
        width=1000,
        height=600,
        full_text="\n".join(l.text for l in lines),
        words=[w for l in lines for w in l.words],
        lines=lines,
        average_confidence=0.90,
        processing_time_sec=0.12,
        blur_score=200.0,
        is_blurry=False,
        skew_angle_deg=0.0,
        deskewed=False,
        enhanced=False,
    )
    doc = DocumentOCRResult(
        filename="bilingual_aadhaar_style.png",
        file_type="png",
        page_count=1,
        pages=[page],
        full_text=page.full_text,
        average_confidence=0.90,
        total_processing_time_sec=0.12,
        pages_per_minute=500.0,
        languages_used="eng+tel",
    )
    extracted = extract_document_info(doc)
    assert extracted["document_type"] == "id_card"
    assert extracted["fields"]["name"]["value"] == "సీతారామ్ రాజు"
    assert extracted["fields"]["date"]["value"] == "1991"
    assert extracted["fields"]["id_number"]["value"] == "9345 6789 0123"
    assert "వరంగల్" in extracted["fields"]["address"]["value"]

    # Partial YOB-only date is uncertain -> safely routed to manual_review
    routed = validate_and_route_document(extracted)
    assert routed["document_status"] == "manual_review"
    assert "date" in routed["fields_requiring_review"]


def test_masking_in_logs_errors_api_audit_and_preview_pixels(tmp_path: Path) -> None:
    # 1. Log & error scrubbing for 12-digit ID, 16-digit VID, and prefixed ID
    assert mask_id_number("9012 3456 7890") == "**** **** 7890"
    assert mask_id_number("9100 2200 3300 4400") == "**** **** **** 4400"
    scrubbed = mask_text_for_logs(
        "Failed on ID 9012 3456 7890 and VID 9100 2200 3300 4400 and KYC-104829"
    )
    assert "9012" not in scrubbed
    assert "3456" not in scrubbed
    assert "9100" not in scrubbed
    assert "2200" not in scrubbed
    assert "KYC-104829" not in scrubbed
    assert "**** **** 7890" in scrubbed
    assert "**** **** **** 4400" in scrubbed

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SensitiveDataFilter())
    tlog = logging.getLogger("aadhaar_mask_test")
    tlog.setLevel(logging.INFO)
    tlog.handlers = [handler]
    tlog.propagate = False
    tlog.info("Checking 9012 3456 7890 and 9100 2200 3300 4400")
    assert "9012" not in stream.getvalue()
    assert "9100" not in stream.getvalue()

    # 2. Pixel-level OCR preview redaction prevents reading raw IDs from preview PNGs
    raw_png = _make_synthetic_aadhaar_style_png()
    ocr_res = process_document_bytes(raw_png, filename="preview_redaction.png")
    extracted = extract_document_info(ocr_res)
    pil_orig = Image.open(io.BytesIO(raw_png)).convert("RGB")
    redacted_preview = draw_field_bounding_boxes(
        pil_orig,
        extracted["fields"],
        sensitive_bboxes=extracted["sensitive_bboxes"],
    )
    redacted_buf = io.BytesIO()
    redacted_preview.save(redacted_buf, format="PNG")
    re_ocr = process_document_bytes(redacted_buf.getvalue(), filename="redacted_preview.png")
    assert "9012" not in re_ocr.full_text
    assert "3456" not in re_ocr.full_text
    assert "9100" not in re_ocr.full_text
    assert "2200" not in re_ocr.full_text

    # 3. Full API + Audit + Error message isolation
    app = create_app(
        db_path=tmp_path / "aadhaar_sec.db",
        configured_users={
            "cust_aad": ("customer", hash_password("CustAadPass#1")),
            "rev_aad": ("reviewer", hash_password("RevAadPass#2")),
        },
    )
    with TestClient(app) as client:
        # Public sample preview PNG must also redact KYC-104829 pixels
        pub_prev = client.get("/public/samples/sample_form.png/preview")
        assert pub_prev.status_code == 200
        pub_ocr = process_document_bytes(pub_prev.content, filename="pub_prev.png")
        assert "KYC-104829" not in pub_ocr.full_text

        c_tok = client.post(
            "/auth/login", json={"username": "cust_aad", "password": "CustAadPass#1"}
        ).json()["access_token"]
        r_tok = client.post(
            "/auth/login", json={"username": "rev_aad", "password": "RevAadPass#2"}
        ).json()["access_token"]
        hc = {"Authorization": f"Bearer {c_tok}"}
        hr = {"Authorization": f"Bearer {r_tok}"}

        up = client.post(
            "/process",
            headers=hc,
            files={"file": ("aadhaar_demo.png", raw_png, "image/png")},
        )
        assert up.status_code == 200
        assert "9012" not in up.text
        assert "9100" not in up.text
        doc_id = up.json()["document"]["document_ref_id"]
        assert up.json()["document"]["fields"]["id_number"]["value"] == "**** **** 7890"

        # Invalid correction with sensitive number in wrong field must NOT leak raw ID in 400 error
        bad_corr = client.post(
            f"/documents/{doc_id}/review",
            headers=hr,
            json={
                "field_name": "date",
                "action": "corrected",
                "corrected_value": "9012 3456 7890",
            },
        )
        assert bad_corr.status_code == 400
        assert "9012" not in bad_corr.text
        assert "3456" not in bad_corr.text

        # Valid reviewer correction with synthetic 12-digit ID masks everywhere including audit logs
        good_corr = client.post(
            f"/documents/{doc_id}/review",
            headers=hr,
            json={
                "field_name": "id_number",
                "action": "corrected",
                "corrected_value": "9876 5432 1098",
                "comment": "Verified synthetic ID 9876 5432 1098",
            },
        )
        assert good_corr.status_code == 200
        assert "9876" not in good_corr.text
        assert "5432" not in good_corr.text
        assert good_corr.json()["document"]["fields"]["id_number"]["value"] == "**** **** 1098"

        audit = client.get(f"/audit-logs?document_id={doc_id}", headers=hr)
        assert audit.status_code == 200
        assert "9876" not in audit.text
        assert "5432" not in audit.text
        assert "9012" not in audit.text
        assert audit.json()["events"][0]["after_value_masked"] == "**** **** 1098"
