"""Phase 5 tests for SQLite persistence, SQL injection safety, and immutable audit logs."""

import io
from pathlib import Path
import sqlite3

import pytest

from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.database import (
    apply_reviewer_action,
    get_connection,
    get_document_record,
    get_review_queue,
    get_summary_metrics,
    init_db,
    list_documents,
    save_processing_result,
)
from src.extraction import extract_document_info
from src.ocr_engine import process_document_bytes, process_document_file
from src.security import get_audit_history, validate_uploaded_file
from src.validation import validate_and_route_document

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def _setup_temp_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "test_kyc.db"
    init_db(db_path)
    return get_connection(db_path)


def test_database_init_and_save_end_to_end_masks_raw_id(tmp_path: Path) -> None:
    conn = _setup_temp_db(tmp_path)
    sample_path = SAMPLE_DIR / "sample_form.png"
    raw_bytes = sample_path.read_bytes()
    upload_meta = validate_uploaded_file(sample_path.name, raw_bytes)

    ocr_res = process_document_file(sample_path)
    extracted = extract_document_info(ocr_res)
    validated = validate_and_route_document(extracted)

    doc_ref_id = save_processing_result(
        conn=conn,
        filename=upload_meta.safe_filename,
        file_type=upload_meta.extension,
        mime_type=upload_meta.mime_type,
        file_size_bytes=upload_meta.size_bytes,
        page_count=ocr_res.page_count,
        average_ocr_confidence=ocr_res.average_confidence,
        processing_time_sec=ocr_res.total_processing_time_sec,
        pages_per_minute=ocr_res.pages_per_minute,
        extraction_result=extracted,
        validation_result=validated,
    )

    record = get_document_record(conn, doc_ref_id)
    assert record is not None
    assert record["document_type"] == "form"
    assert record["processing_status"] == "auto_approved"
    assert record["review_status"] == "not_required"
    assert record["fields"]["name"]["value"] == "Aarav Sharma"
    # Raw ID KYC-104829 must NEVER be stored unmasked in SQLite.
    assert record["fields"]["id_number"]["value"] == "******4829"
    assert record["fields"]["id_number"]["normalized_value"] == "******4829"

    # Verify raw ID does not appear anywhere in raw SQLite table text.
    raw_rows = conn.execute(
        "SELECT masked_value, normalized_value, errors_json FROM extracted_fields"
    ).fetchall()
    for row in raw_rows:
        assert "KYC-104829" not in str(tuple(row))

    audit_events = get_audit_history(conn, document_ref_id=doc_ref_id)
    assert len(audit_events) == 1
    assert audit_events[0].action_type == "DOCUMENT_PROCESSED"
    conn.close()


def test_review_queue_and_reviewer_correction_audit_history(tmp_path: Path) -> None:
    conn = _setup_temp_db(tmp_path)

    # Create a form with an invalid ID so it enters manual_review.
    pil_img = render_document_image(
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-4100",
            "Full Name: Priya Reddy",
            "Date: 2026-12-08",
            "ID Number: 99-BAD",
            "Address: 99 Riverfront Road, Vizag 530001",
        ],
    )
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    raw_bytes = buf.getvalue()
    upload_meta = validate_uploaded_file("review_form.png", raw_bytes)

    ocr_res = process_document_bytes(raw_bytes, filename="review_form.png")
    extracted = extract_document_info(ocr_res)
    validated = validate_and_route_document(extracted)

    doc_ref_id = save_processing_result(
        conn=conn,
        filename=upload_meta.safe_filename,
        file_type=upload_meta.extension,
        mime_type=upload_meta.mime_type,
        file_size_bytes=upload_meta.size_bytes,
        page_count=ocr_res.page_count,
        average_ocr_confidence=ocr_res.average_confidence,
        processing_time_sec=ocr_res.total_processing_time_sec,
        pages_per_minute=ocr_res.pages_per_minute,
        extraction_result=extracted,
        validation_result=validated,
    )

    queue = get_review_queue(conn)
    assert len(queue) == 1
    assert queue[0]["document_ref_id"] == doc_ref_id
    assert queue[0]["fields"]["id_number"]["requires_review"] is True

    # Reviewer corrects the invalid ID number with a valid synthetic ID.
    updated = apply_reviewer_action(
        conn=conn,
        document_ref_id=doc_ref_id,
        field_name="id_number",
        action="corrected",
        corrected_value="DEMO-998877",
        reviewer_id="reviewer_demo_01",
        comment="Corrected OCR misread",
    )
    assert updated["review_status"] == "corrected"
    assert updated["processing_status"] == "reviewed_approved"
    assert updated["fields"]["id_number"]["value"] == "*******8877"
    assert updated["fields"]["id_number"]["validation_status"] == "valid"
    assert get_review_queue(conn) == []

    # Verify audit history records masked before/after values, never raw DEMO-998877.
    events = get_audit_history(conn, document_ref_id=doc_ref_id)
    assert len(events) == 2
    latest = events[0]
    assert latest.action_type == "REVIEW_CORRECTED"
    assert latest.actor_id == "reviewer_demo_01"
    assert latest.field_name == "id_number"
    assert latest.before_value_masked == "***BAD"
    assert latest.after_value_masked == "*******8877"
    assert "DEMO-998877" not in str(latest.to_dict())

    metrics = get_summary_metrics(conn)
    assert metrics["total_documents"] == 1
    assert metrics["successfully_processed"] == 1
    assert metrics["needs_human_review"] == 0
    conn.close()


def test_sql_injection_resistance_with_parameterized_queries(tmp_path: Path) -> None:
    conn = _setup_temp_db(tmp_path)
    sample_path = SAMPLE_DIR / "sample_receipt.png"
    ocr_res = process_document_file(sample_path)
    extracted = extract_document_info(ocr_res)
    validated = validate_and_route_document(extracted)

    save_processing_result(
        conn=conn,
        filename="sample_receipt.png'; DROP TABLE documents; --.png",
        file_type="png",
        mime_type="image/png",
        file_size_bytes=sample_path.stat().st_size,
        page_count=1,
        average_ocr_confidence=ocr_res.average_confidence,
        processing_time_sec=ocr_res.total_processing_time_sec,
        pages_per_minute=ocr_res.pages_per_minute,
        extraction_result=extracted,
        validation_result=validated,
    )

    assert get_document_record(conn, "doc_1' OR '1'='1") is None
    assert list_documents(conn, processing_status="auto_approved' OR '1'='1") == []
    # Table remains intact and contains the single saved row.
    docs = list_documents(conn)
    assert len(docs) == 1
    conn.close()


def test_audit_log_immutability_triggers(tmp_path: Path) -> None:
    conn = _setup_temp_db(tmp_path)
    sample_path = SAMPLE_DIR / "sample_id_card.png"
    ocr_res = process_document_file(sample_path)
    extracted = extract_document_info(ocr_res)
    validated = validate_and_route_document(extracted)

    doc_ref_id = save_processing_result(
        conn=conn,
        filename="sample_id_card.png",
        file_type="png",
        mime_type="image/png",
        file_size_bytes=sample_path.stat().st_size,
        page_count=1,
        average_ocr_confidence=ocr_res.average_confidence,
        processing_time_sec=ocr_res.total_processing_time_sec,
        pages_per_minute=ocr_res.pages_per_minute,
        extraction_result=extracted,
        validation_result=validated,
    )

    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(
            "UPDATE audit_logs SET action_type = 'TAMPERED' WHERE document_ref_id = ?",
            (doc_ref_id,),
        )

    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(
            "DELETE FROM audit_logs WHERE document_ref_id = ?",
            (doc_ref_id,),
        )
    conn.close()
