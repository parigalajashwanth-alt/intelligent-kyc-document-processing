"""Phase 6 FastAPI endpoint tests using FastAPI TestClient."""

import io
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.security import hash_password

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(
        db_path=tmp_path / "api_test.db",
        configured_users={
            "reviewer_alice": ("reviewer", hash_password("TestReviewerPass#1"))
        },
    )
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_headers(client: TestClient) -> dict[str, str]:
    login = client.post(
        "/auth/login",
        json={"username": "reviewer_alice", "password": "TestReviewerPass#1"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _png_bytes_from_lines(title: str, lines: list[str]) -> bytes:
    img = render_document_image(title=title, lines=lines)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_health_and_swagger_docs(client: TestClient) -> None:
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["tesseract_available"] is True
    assert "eng" in body["available_languages"]
    assert "demo" in body["demo_disclaimer"].lower()

    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_process_valid_document_and_retrieve_masked_record(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    sample_path = SAMPLE_DIR / "sample_form.png"
    with sample_path.open("rb") as handle:
        resp = client.post(
            "/process",
            headers=auth_headers,
            files={"file": ("sample_form.png", handle, "image/png")},
        )

    assert resp.status_code == 200
    payload = resp.json()
    # Raw ID KYC-104829 must NEVER appear anywhere in API response.
    assert "KYC-104829" not in resp.text

    doc = payload["document"]
    doc_id = doc["document_ref_id"]
    assert doc["document_type"] == "form"
    assert doc["processing_status"] == "auto_approved"
    assert doc["fields"]["name"]["value"] == "Aarav Sharma"
    assert doc["fields"]["id_number"]["value"] == "******4829"
    assert doc["processing_time_sec"] > 0.0
    assert doc["pages_per_minute"] > 0.0
    assert len(payload["page_metrics"]) == 1

    get_resp = client.get(f"/documents/{doc_id}", headers=auth_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["fields"]["id_number"]["value"] == "******4829"

    missing_resp = client.get("/documents/doc_does_not_exist", headers=auth_headers)
    assert missing_resp.status_code == 404


def test_process_invalid_uploads_return_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    bad_ext = client.post(
        "/process",
        headers=auth_headers,
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert bad_ext.status_code == 400

    fake_png = client.post(
        "/process",
        headers=auth_headers,
        files={"file": ("fake.png", b"not really a png", "image/png")},
    )
    assert fake_png.status_code == 400

    empty_file = client.post(
        "/process",
        headers=auth_headers,
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert empty_file.status_code == 400


def test_review_queue_correction_metrics_and_audit_flow(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    # 1. Process clean form (authenticated reviewer upload)
    with (SAMPLE_DIR / "sample_form.png").open("rb") as handle:
        r1 = client.post(
            "/process",
            headers=auth_headers,
            files={"file": ("sample_form.png", handle, "image/png")},
        )
    assert r1.status_code == 200

    # 2. Process form with invalid demo ID -> manual_review
    review_png = _png_bytes_from_lines(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-6001",
            "Full Name: Priya Reddy",
            "Date: 2026-12-08",
            "ID Number: 99-BAD",
            "Address: 99 Riverfront Road, Vizag 530001",
        ],
    )
    r2 = client.post(
        "/process",
        headers=auth_headers,
        files={"file": ("needs_review.png", review_png, "image/png")},
    )
    assert r2.status_code == 200
    review_doc_id = r2.json()["document"]["document_ref_id"]
    assert r2.json()["document"]["processing_status"] == "manual_review"

    # 3. Check list & review-queue endpoints (authenticated reviewer)
    docs_resp = client.get("/documents", headers=auth_headers)
    assert docs_resp.status_code == 200
    assert docs_resp.json()["count"] == 2

    queue_resp = client.get("/review-queue", headers=auth_headers)
    assert queue_resp.status_code == 200
    assert queue_resp.json()["count"] == 1
    assert queue_resp.json()["items"][0]["document_ref_id"] == review_doc_id

    # 4. Invalid correction rejected cleanly with 400
    bad_corr = client.post(
        f"/documents/{review_doc_id}/review",
        headers=auth_headers,
        json={
            "field_name": "id_number",
            "action": "corrected",
            "corrected_value": "12",
        },
    )
    assert bad_corr.status_code == 400

    # 5. Valid correction applied, masked, and audited
    good_corr = client.post(
        f"/documents/{review_doc_id}/review",
        headers=auth_headers,
        json={
            "field_name": "id_number",
            "action": "corrected",
            "corrected_value": "DEMO-998877",
            "comment": "Fixed OCR misread",
        },
    )
    assert good_corr.status_code == 200
    assert "DEMO-998877" not in good_corr.text
    updated_doc = good_corr.json()["document"]
    assert updated_doc["processing_status"] == "reviewed_approved"
    assert updated_doc["review_status"] == "corrected"
    assert updated_doc["fields"]["id_number"]["value"] == "*******8877"

    # 6. Review queue is now empty, metrics updated, audit trail complete
    assert client.get("/review-queue", headers=auth_headers).json()["count"] == 0

    metrics = client.get("/metrics", headers=auth_headers).json()
    assert metrics["total_documents"] == 2
    assert metrics["successfully_processed"] == 2
    assert metrics["needs_human_review"] == 0
    assert metrics["rejected_documents"] == 0
    assert metrics["avg_processing_time_sec"] > 0.0

    audit_resp = client.get(
        f"/audit-logs?document_id={review_doc_id}", headers=auth_headers
    )
    assert audit_resp.status_code == 200
    assert "DEMO-998877" not in audit_resp.text
    events = audit_resp.json()["events"]
    assert len(events) == 2
    assert events[0]["action_type"] == "REVIEW_CORRECTED"
    assert events[0]["actor_id"] == "reviewer_alice"
    assert events[0]["after_value_masked"] == "*******8877"
