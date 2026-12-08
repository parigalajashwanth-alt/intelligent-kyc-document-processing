"""Phase 8 end-to-end tests covering full pipeline, formats, edge cases, review, and benchmark."""

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageFilter
import pytest

from app.api_client import ApiClientError, KYCApiClient
from app.main import create_app
from app.review import draw_field_bounding_boxes, render_preview_image_from_bytes
from datasets.benchmark import run_full_benchmark
from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.security import hash_password

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


@pytest.fixture()
def e2e_client(tmp_path: Path) -> KYCApiClient:
    app = create_app(
        db_path=tmp_path / "e2e_kyc.db",
        configured_users={
            "reviewer_e2e": ("reviewer", hash_password("E2EReviewerPass#1"))
        },
    )
    with TestClient(app) as tc:
        client = KYCApiClient(base_url=str(tc.base_url), client=tc)
        client.login("reviewer_e2e", "E2EReviewerPass#1")
        yield client


def test_e2e_png_jpeg_and_multipage_pdf_pipeline(e2e_client: KYCApiClient) -> None:
    test_cases = [
        ("sample_form.png", "image/png", "form", "auto_approved", "******4829"),
        ("form_varied_labels.jpg", "image/jpeg", "form", "auto_approved", "*******1920"),
        ("form_multipage.pdf", "application/pdf", "form", "auto_approved", "******4120"),
        ("id_card_skewed_blur.png", "image/png", "id_card", "auto_approved", "******0244"),
        ("letter_signature_fallback.png", "image/png", "letter", "auto_approved", "******5588"),
    ]

    for fname, mime, exp_type, exp_status, exp_masked_id in test_cases:
        file_bytes = (SAMPLE_DIR / fname).read_bytes()
        resp = e2e_client.process_document(
            file_bytes=file_bytes,
            filename=fname,
            content_type=mime,
        )
        doc = resp["document"]
        assert doc["document_type"] == exp_type
        assert doc["processing_status"] == exp_status
        assert doc["fields"]["id_number"]["value"] == exp_masked_id
        assert doc["processing_time_sec"] < 3.0 * doc["page_count"]

        # Verify UI preview & bounding-box annotation works for every format.
        preview = render_preview_image_from_bytes(file_bytes, fname)
        assert preview is not None
        annotated = draw_field_bounding_boxes(preview, doc["fields"])
        assert annotated.size == preview.size

    docs = e2e_client.list_documents()
    assert docs["count"] == len(test_cases)

    metrics = e2e_client.get_metrics()
    assert metrics["total_documents"] == len(test_cases)
    assert metrics["successfully_processed"] == len(test_cases)
    assert metrics["avg_processing_time_sec"] < 3.0


def test_e2e_blank_blurry_corrupt_and_unsupported_inputs(
    e2e_client: KYCApiClient,
) -> None:
    # 1. Blank PNG -> saved as rejected (not crash)
    blank_buf = io.BytesIO()
    Image.new("RGB", (600, 300), "white").save(blank_buf, format="PNG")
    blank_resp = e2e_client.process_document(
        blank_buf.getvalue(), "blank.png", "image/png"
    )
    assert blank_resp["document"]["processing_status"] == "rejected"

    # 2. Blurry but readable image -> processed safely, blur metric reported
    blurry_img = render_document_image(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-9991",
            "Full Name: Demo Blurry",
            "Date: 2026-12-08",
            "ID Number: KYC-123456",
            "Address: 10 Main Road, Pune 411001",
        ],
    ).filter(ImageFilter.GaussianBlur(radius=2.0))
    blurry_buf = io.BytesIO()
    blurry_img.save(blurry_buf, format="PNG")
    blurry_resp = e2e_client.process_document(
        blurry_buf.getvalue(), "blurry.png", "image/png"
    )
    assert blurry_resp["page_metrics"][0]["is_blurry"] is True
    assert blurry_resp["document"]["processing_status"] in {
        "auto_approved",
        "manual_review",
    }

    # 3. Unsupported extension
    with pytest.raises(ApiClientError) as exc_ext:
        e2e_client.process_document(b"plain text", "notes.txt", "text/plain")
    assert exc_ext.value.status_code == 400

    # 4. Fake JPEG (magic bytes mismatch)
    with pytest.raises(ApiClientError) as exc_fake:
        e2e_client.process_document(b"not-a-jpeg", "fake.jpg", "image/jpeg")
    assert exc_fake.value.status_code == 400

    # 5. Corrupt PDF
    with pytest.raises(ApiClientError) as exc_pdf:
        e2e_client.process_document(b"%PDF-broken-body", "broken.pdf", "application/pdf")
    assert exc_pdf.value.status_code == 400


def test_e2e_human_review_approve_correct_and_reject_actions(
    e2e_client: KYCApiClient,
) -> None:
    # Missing ID form -> manual_review -> reviewer corrects ID
    missing_id_bytes = (SAMPLE_DIR / "form_missing_id.png").read_bytes()
    r_corr = e2e_client.process_document(
        missing_id_bytes, "form_missing_id.png", "image/png"
    )
    doc1_id = r_corr["document"]["document_ref_id"]
    assert r_corr["document"]["processing_status"] == "manual_review"

    corrected = e2e_client.submit_review(
        document_id=doc1_id,
        field_name="id_number",
        action="corrected",
        corrected_value="KYC-990011",
        comment="Added missing synthetic ID",
    )
    assert corrected["document"]["processing_status"] == "reviewed_approved"
    assert corrected["document"]["fields"]["id_number"]["value"] == "******0011"
    assert "KYC-990011" not in str(corrected)

    # Missing date receipt -> manual_review -> reviewer rejects
    missing_date_bytes = (SAMPLE_DIR / "receipt_missing_date.png").read_bytes()
    r_rej = e2e_client.process_document(
        missing_date_bytes, "receipt_missing_date.png", "image/png"
    )
    doc2_id = r_rej["document"]["document_ref_id"]
    rejected = e2e_client.submit_review(
        document_id=doc2_id,
        field_name="date",
        action="rejected",
        comment="Date unreadable/missing",
    )
    assert rejected["document"]["processing_status"] == "rejected"

    # Low-threshold manual_review form -> reviewer approves
    clean_bytes = (SAMPLE_DIR / "sample_form.png").read_bytes()
    r_app = e2e_client.process_document(
        clean_bytes,
        "sample_form.png",
        "image/png",
        confidence_threshold=0.99,
    )
    doc3_id = r_app["document"]["document_ref_id"]
    assert r_app["document"]["processing_status"] == "manual_review"
    for flagged_field in r_app["fields_requiring_review"]:
        res = e2e_client.submit_review(
            document_id=doc3_id,
            field_name=flagged_field,
            action="approved",
            comment="Confirmed legible",
        )
    assert res["document"]["processing_status"] == "reviewed_approved"

    assert e2e_client.get_review_queue()["count"] == 0
    metrics = e2e_client.get_metrics()
    assert metrics["total_documents"] == 3
    assert metrics["successfully_processed"] == 2
    assert metrics["rejected_documents"] == 1

    audit = e2e_client.get_audit_logs()
    assert audit["count"] >= 6
    assert "KYC-990011" not in str(audit)


def test_benchmark_metrics_and_cpu_target_on_synthetic_suite() -> None:
    report = run_full_benchmark(SAMPLE_DIR)
    proposed = report["proposed"]
    baseline = report["baseline"]

    assert proposed["total_documents"] == 16
    assert proposed["classification_accuracy"] >= 0.90
    assert proposed["overall_field_metrics"]["f1"] >= 0.85
    assert proposed["cpu_performance"]["meets_under_3s_per_page"] is True
    assert (
        proposed["stp_rate_valid_complete_docs"]
        >= baseline["stp_rate_valid_complete_docs"]
    )
