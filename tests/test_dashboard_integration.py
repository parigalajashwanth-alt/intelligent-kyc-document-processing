"""Phase 7 integration tests for dashboard API client, preview helpers, and FastAPI flow."""

import io
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest

from app.api_client import ApiClientError, KYCApiClient
from app.main import create_app
from app.review import (
    build_fields_dataframe,
    draw_field_bounding_boxes,
    render_preview_image_from_bytes,
)
from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


@pytest.fixture()
def api_client(tmp_path: Path) -> KYCApiClient:
    fastapi_app = create_app(db_path=tmp_path / "dashboard_integration.db")
    with TestClient(fastapi_app) as test_client:
        yield KYCApiClient(base_url=str(test_client.base_url), client=test_client)


def test_dashboard_client_full_upload_review_metrics_audit_flow(
    api_client: KYCApiClient,
) -> None:
    health = api_client.get_health()
    assert health["status"] == "ok"

    # 1. Upload valid synthetic form via KYCApiClient
    sample_path = SAMPLE_DIR / "sample_form.png"
    res1 = api_client.process_document(
        file_bytes=sample_path.read_bytes(),
        filename="sample_form.png",
        content_type="image/png",
    )
    assert res1["document"]["processing_status"] == "auto_approved"
    assert res1["document"]["fields"]["id_number"]["value"] == "******4829"

    # 2. Upload synthetic form requiring human review
    review_img = render_document_image(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-7100",
            "Full Name: Kavya Menon",
            "Date: 2026-12-08",
            "ID Number: 99-BAD",
            "Address: 12 Residency Road, Bengaluru 560025",
        ],
    )
    buf = io.BytesIO()
    review_img.save(buf, format="PNG")
    res2 = api_client.process_document(
        file_bytes=buf.getvalue(),
        filename="needs_review.png",
        content_type="image/png",
    )
    review_doc_id = res2["document"]["document_ref_id"]
    assert res2["document"]["processing_status"] == "manual_review"

    # 3. Verify dashboard metrics & recent documents
    metrics = api_client.get_metrics()
    assert metrics["total_documents"] == 2
    assert metrics["successfully_processed"] == 1
    assert metrics["needs_human_review"] == 1
    assert metrics["rejected_documents"] == 0
    assert metrics["avg_processing_time_sec"] > 0.0

    docs = api_client.list_documents()
    assert docs["count"] == 2

    # 4. Verify review queue and submit reviewer correction
    queue = api_client.get_review_queue()
    assert queue["count"] == 1
    assert queue["items"][0]["document_ref_id"] == review_doc_id

    review_resp = api_client.submit_review(
        document_id=review_doc_id,
        field_name="id_number",
        action="corrected",
        corrected_value="DEMO-998877",
        reviewer_id="reviewer_ui_01",
        comment="Corrected from UI",
    )
    assert review_resp["document"]["processing_status"] == "reviewed_approved"
    assert review_resp["document"]["fields"]["id_number"]["value"] == "*******8877"

    # 5. Verify audit history & post-review metrics
    audit = api_client.get_audit_logs(document_id=review_doc_id)
    assert audit["count"] == 2
    assert audit["events"][0]["action_type"] == "REVIEW_CORRECTED"
    assert audit["events"][0]["after_value_masked"] == "*******8877"
    assert "DEMO-998877" not in str(audit)

    updated_metrics = api_client.get_metrics()
    assert updated_metrics["successfully_processed"] == 2
    assert updated_metrics["needs_human_review"] == 0


def test_api_client_handles_connection_and_http_errors_gracefully() -> None:
    def _failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    broken_client = KYCApiClient(
        base_url="http://127.0.0.1:59999",
        transport=httpx.MockTransport(_failing_handler),
    )
    with pytest.raises(ApiClientError, match="Cannot reach FastAPI backend"):
        broken_client.get_health()


def test_preview_rendering_bounding_boxes_and_dataframe_helpers(
    api_client: KYCApiClient,
) -> None:
    sample_path = SAMPLE_DIR / "sample_form.png"
    sample_bytes = sample_path.read_bytes()
    res = api_client.process_document(
        file_bytes=sample_bytes,
        filename="sample_form.png",
        content_type="image/png",
    )
    fields = res["document"]["fields"]

    pil_img = render_preview_image_from_bytes(sample_bytes, "sample_form.png")
    assert pil_img is not None
    annotated = draw_field_bounding_boxes(pil_img, fields, highlight_field="name")
    assert annotated.size == pil_img.size

    # Also verify PDF preview rasterization works cleanly.
    pdf_buf = io.BytesIO()
    Image.new("RGB", (600, 400), "white").save(pdf_buf, format="PDF")
    pdf_preview = render_preview_image_from_bytes(pdf_buf.getvalue(), "demo.pdf")
    assert pdf_preview is not None

    df = build_fields_dataframe(fields)
    assert list(df["Field"]) == ["name", "date", "id_number", "address"]
    id_row = df[df["Field"] == "id_number"].iloc[0]
    assert id_row["Extracted Value (Masked)"] == "******4829"
