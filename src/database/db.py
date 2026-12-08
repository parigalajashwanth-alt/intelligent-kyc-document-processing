"""SQLite connection management, CRUD operations, and review workflow persistence."""

import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Optional
import uuid

from src.config import get_settings
from src.database.models import DocumentRecord, SCHEMA_SQL, StoredFieldRecord
from src.security.audit import record_audit_event, utc_now_iso
from src.security.file_validator import sanitize_filename
from src.security.masking import (
    mask_field_value,
    mask_text_for_logs,
    sanitize_fields_for_persistence,
)
from src.validation.rules import (
    ALL_FIELDS,
    validate_address,
    validate_date,
    validate_id_number,
    validate_name,
)

logger = logging.getLogger(__name__)

VALID_REVIEW_ACTIONS = {"approved", "corrected", "rejected"}


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row mapping and foreign keys enabled."""
    resolved_path = Path(db_path) if db_path is not None else get_settings().database_path
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved_path), check_same_thread=False, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def _ensure_migrations(conn: sqlite3.Connection) -> None:
    """Safely migrate existing SQLite databases created before multi-portal support."""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(documents)").fetchall()
    }
    if "owner_username" not in cols:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN owner_username TEXT NOT NULL DEFAULT 'system'"
        )
    if "owner_role" not in cols:
        conn.execute(
            "ALTER TABLE documents ADD COLUMN owner_role TEXT NOT NULL DEFAULT 'reviewer'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_documents_owner ON documents (owner_username, id)"
    )


def init_db(db_path: Optional[Path] = None) -> Path:
    """Initialize SQLite tables, indexes, migrations, and append-only audit triggers."""
    resolved_path = Path(db_path) if db_path is not None else get_settings().database_path
    with get_connection(resolved_path) as conn:
        conn.executescript(SCHEMA_SQL)
        _ensure_migrations(conn)
        conn.commit()
    return resolved_path


def _generate_document_ref_id() -> str:
    """Generate a non-sequential document reference identifier."""
    return f"doc_{uuid.uuid4().hex[:12]}"


def _determine_initial_review_status(processing_status: str) -> str:
    """Map initial processing status to initial review queue status."""
    if processing_status == "auto_approved":
        return "not_required"
    if processing_status == "manual_review":
        return "pending_review"
    return "rejected"


def save_processing_result(
    conn: sqlite3.Connection,
    filename: str,
    file_type: str,
    mime_type: str,
    file_size_bytes: int,
    page_count: int,
    average_ocr_confidence: float,
    processing_time_sec: float,
    pages_per_minute: float,
    extraction_result: dict[str, Any],
    validation_result: dict[str, Any],
    actor_id: str = "system",
    owner_username: Optional[str] = None,
    owner_role: str = "reviewer",
) -> str:
    """Persist processed document metadata, masked fields, and an audit event.

    Raw uploaded images and unmasked sensitive ID numbers are never stored.
    """
    doc_ref_id = _generate_document_ref_id()
    safe_name = sanitize_filename(filename)
    now = utc_now_iso()
    effective_owner = (owner_username or actor_id or "system").strip()

    document_type = str(
        validation_result.get("document_type")
        or extraction_result.get("document_type")
        or "unknown"
    )
    cls_conf = float(extraction_result.get("classification_confidence") or 0.0)
    cls_reasons = extraction_result.get("classification_reasons") or []
    processing_status = str(validation_result.get("document_status") or "manual_review")
    review_status = _determine_initial_review_status(processing_status)
    validation_reasons = [
        mask_text_for_logs(str(r)) for r in (validation_result.get("reasons") or [])
    ]

    conn.execute(
        """
        INSERT INTO documents (
            document_ref_id, owner_username, owner_role, filename, file_type, mime_type, file_size_bytes,
            page_count, document_type, classification_confidence,
            classification_reasons_json, processing_status, review_status,
            average_ocr_confidence, processing_time_sec, pages_per_minute,
            validation_reasons_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc_ref_id,
            effective_owner,
            owner_role,
            safe_name,
            file_type,
            mime_type,
            int(file_size_bytes),
            int(page_count),
            document_type,
            cls_conf,
            json.dumps(cls_reasons),
            processing_status,
            review_status,
            float(average_ocr_confidence),
            float(processing_time_sec),
            float(pages_per_minute),
            json.dumps(validation_reasons),
            now,
            now,
        ),
    )

    raw_validated_fields = validation_result.get("fields") or {}
    safe_fields = sanitize_fields_for_persistence(raw_validated_fields)

    for field_name in ALL_FIELDS:
        fdata = safe_fields.get(field_name)
        if not fdata:
            continue
        requires_review = bool(fdata.get("requires_review", False))
        review_action = "pending" if requires_review else "auto"
        safe_errors = [mask_text_for_logs(str(e)) for e in (fdata.get("errors") or [])]

        conn.execute(
            """
            INSERT INTO extracted_fields (
                document_ref_id, field_name, masked_value, normalized_value,
                confidence, bbox_json, extraction_status, validation_status,
                confidence_status, required, requires_review, review_action,
                errors_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_ref_id,
                field_name,
                fdata.get("value"),
                fdata.get("normalized_value"),
                fdata.get("confidence"),
                json.dumps(fdata.get("bbox")) if fdata.get("bbox") is not None else None,
                str(fdata.get("extraction_status") or "missing"),
                str(fdata.get("validation_status") or "missing"),
                str(fdata.get("confidence_status") or "not_applicable"),
                1 if fdata.get("required") else 0,
                1 if requires_review else 0,
                review_action,
                json.dumps(safe_errors),
                now,
            ),
        )

    conn.commit()

    action_type = (
        "DOCUMENT_REJECTED" if processing_status == "rejected" else "DOCUMENT_PROCESSED"
    )
    record_audit_event(
        conn=conn,
        document_ref_id=doc_ref_id,
        action_type=action_type,
        actor_id=actor_id,
        details={
            "document_type": document_type,
            "processing_status": processing_status,
            "review_status": review_status,
            "fields_requiring_review": validation_result.get(
                "fields_requiring_review", []
            ),
        },
    )

    logger.info(
        "Saved document ref=%s type=%s status=%s",
        doc_ref_id,
        document_type,
        processing_status,
    )
    return doc_ref_id


def _load_fields_for_document(
    conn: sqlite3.Connection, document_ref_id: str
) -> dict[str, StoredFieldRecord]:
    rows = conn.execute(
        """
        SELECT field_name, masked_value, normalized_value, confidence, bbox_json,
               extraction_status, validation_status, confidence_status, required,
               requires_review, review_action, errors_json, updated_at
        FROM extracted_fields
        WHERE document_ref_id = ?
        ORDER BY id ASC
        """,
        (document_ref_id,),
    ).fetchall()

    fields: dict[str, StoredFieldRecord] = {}
    for row in rows:
        bbox = json.loads(row["bbox_json"]) if row["bbox_json"] else None
        fields[row["field_name"]] = StoredFieldRecord(
            field_name=row["field_name"],
            masked_value=row["masked_value"],
            normalized_value=row["normalized_value"],
            confidence=row["confidence"],
            bbox=bbox,
            extraction_status=row["extraction_status"],
            validation_status=row["validation_status"],
            confidence_status=row["confidence_status"],
            required=bool(row["required"]),
            requires_review=bool(row["requires_review"]),
            review_action=row["review_action"],
            errors=json.loads(row["errors_json"] or "[]"),
            updated_at=row["updated_at"],
        )
    return fields


def get_document_record(
    conn: sqlite3.Connection, document_ref_id: str
) -> Optional[dict[str, Any]]:
    """Retrieve a single document and its stored masked fields."""
    row = conn.execute(
        """
        SELECT document_ref_id, owner_username, owner_role, filename, file_type, mime_type, file_size_bytes,
               page_count, document_type, classification_confidence,
               classification_reasons_json, processing_status, review_status,
               average_ocr_confidence, processing_time_sec, pages_per_minute,
               validation_reasons_json, created_at, updated_at
        FROM documents
        WHERE document_ref_id = ?
        """,
        (document_ref_id,),
    ).fetchone()
    if row is None:
        return None

    fields = _load_fields_for_document(conn, document_ref_id)
    record = DocumentRecord(
        document_ref_id=row["document_ref_id"],
        owner_username=row["owner_username"] or "system",
        owner_role=row["owner_role"] or "reviewer",
        filename=row["filename"],
        file_type=row["file_type"],
        mime_type=row["mime_type"],
        file_size_bytes=int(row["file_size_bytes"]),
        page_count=int(row["page_count"]),
        document_type=row["document_type"],
        classification_confidence=float(row["classification_confidence"]),
        classification_reasons=json.loads(row["classification_reasons_json"] or "[]"),
        processing_status=row["processing_status"],
        review_status=row["review_status"],
        average_ocr_confidence=float(row["average_ocr_confidence"]),
        processing_time_sec=float(row["processing_time_sec"]),
        pages_per_minute=float(row["pages_per_minute"]),
        validation_reasons=json.loads(row["validation_reasons_json"] or "[]"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        fields=fields,
    )
    return record.to_dict()


def list_documents(
    conn: sqlite3.Connection,
    processing_status: Optional[str] = None,
    review_status: Optional[str] = None,
    owner_username: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List processed document summaries ordered newest-first."""
    conditions: list[str] = []
    params: list[Any] = []

    if processing_status:
        conditions.append("processing_status = ?")
        params.append(processing_status)
    if review_status:
        conditions.append("review_status = ?")
        params.append(review_status)
    if owner_username:
        conditions.append("owner_username = ?")
        params.append(owner_username)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(int(limit))

    rows = conn.execute(
        f"""
        SELECT document_ref_id, owner_username, owner_role, filename, file_type, document_type,
               classification_confidence, processing_status, review_status,
               average_ocr_confidence, processing_time_sec, pages_per_minute,
               created_at, updated_at
        FROM documents
        {where_clause}
        ORDER BY id DESC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()

    return [dict(row) for row in rows]


def get_review_queue(
    conn: sqlite3.Connection, limit: int = 50
) -> list[dict[str, Any]]:
    """Return documents awaiting human review along with their fields."""
    rows = conn.execute(
        """
        SELECT document_ref_id
        FROM documents
        WHERE review_status = ?
        ORDER BY id ASC
        LIMIT ?
        """,
        ("pending_review", int(limit)),
    ).fetchall()

    queue: list[dict[str, Any]] = []
    for row in rows:
        record = get_document_record(conn, row["document_ref_id"])
        if record is not None:
            queue.append(record)
    return queue


def _validate_corrected_field_value(
    field_name: str, corrected_value: str
) -> tuple[bool, list[str], Optional[str]]:
    """Validate a reviewer's manually corrected value using Phase 4 rules."""
    if field_name == "name":
        return validate_name(corrected_value)
    if field_name == "date":
        return validate_date(corrected_value)
    if field_name == "id_number":
        return validate_id_number(corrected_value)
    if field_name == "address":
        return validate_address(corrected_value)
    return True, [], corrected_value.strip()


def apply_reviewer_action(
    conn: sqlite3.Connection,
    document_ref_id: str,
    field_name: str,
    action: str,
    corrected_value: Optional[str] = None,
    reviewer_id: str = "demo_reviewer_01",
    comment: str = "",
) -> dict[str, Any]:
    """Record a human reviewer's approve, correct, or reject decision."""
    if action not in VALID_REVIEW_ACTIONS:
        raise ValueError(
            f"Invalid review action '{action}'. Expected one of {sorted(VALID_REVIEW_ACTIONS)}."
        )
    if field_name not in ALL_FIELDS:
        raise ValueError(f"Unknown field name '{field_name}'.")

    existing_doc = get_document_record(conn, document_ref_id)
    if existing_doc is None:
        raise LookupError(f"Document '{document_ref_id}' not found.")

    field_row = conn.execute(
        """
        SELECT masked_value, normalized_value, validation_status
        FROM extracted_fields
        WHERE document_ref_id = ? AND field_name = ?
        """,
        (document_ref_id, field_name),
    ).fetchone()
    if field_row is None:
        raise LookupError(
            f"Field '{field_name}' not found for document '{document_ref_id}'."
        )

    before_masked = field_row["masked_value"]
    now = utc_now_iso()

    if action == "corrected":
        if corrected_value is None or not str(corrected_value).strip():
            raise ValueError("A non-empty corrected_value is required for action 'corrected'.")
        ok, errs, normalized = _validate_corrected_field_value(
            field_name, str(corrected_value)
        )
        if not ok:
            raise ValueError(f"Corrected value for '{field_name}' is invalid: {'; '.join(errs)}")

        after_masked = mask_field_value(field_name, str(corrected_value).strip())
        stored_normalized = (
            mask_field_value(field_name, normalized) if normalized else after_masked
        )
        new_validation_status = "valid"
        new_errors: list[str] = []
    elif action == "approved":
        after_masked = before_masked
        stored_normalized = field_row["normalized_value"]
        new_validation_status = "valid"
        new_errors = []
    else:  # rejected
        after_masked = before_masked
        stored_normalized = field_row["normalized_value"]
        new_validation_status = "invalid"
        new_errors = [comment.strip() or "Rejected by human reviewer."]

    conn.execute(
        """
        UPDATE extracted_fields
        SET masked_value = ?,
            normalized_value = ?,
            validation_status = ?,
            requires_review = 0,
            review_action = ?,
            errors_json = ?,
            updated_at = ?
        WHERE document_ref_id = ? AND field_name = ?
        """,
        (
            after_masked,
            stored_normalized,
            new_validation_status,
            action,
            json.dumps(new_errors),
            now,
            document_ref_id,
            field_name,
        ),
    )

    # Recompute document-level review_status and processing_status.
    all_field_rows = conn.execute(
        """
        SELECT requires_review, review_action
        FROM extracted_fields
        WHERE document_ref_id = ?
        """,
        (document_ref_id,),
    ).fetchall()

    actions_set = {r["review_action"] for r in all_field_rows}
    still_pending = any(bool(r["requires_review"]) for r in all_field_rows)

    if "rejected" in actions_set:
        doc_review_status = "rejected"
        doc_processing_status = "rejected"
    elif still_pending:
        doc_review_status = "pending_review"
        doc_processing_status = "manual_review"
    elif "corrected" in actions_set:
        doc_review_status = "corrected"
        doc_processing_status = "reviewed_approved"
    else:
        doc_review_status = "approved"
        doc_processing_status = "reviewed_approved"

    conn.execute(
        """
        UPDATE documents
        SET review_status = ?, processing_status = ?, updated_at = ?
        WHERE document_ref_id = ?
        """,
        (doc_review_status, doc_processing_status, now, document_ref_id),
    )
    conn.commit()

    record_audit_event(
        conn=conn,
        document_ref_id=document_ref_id,
        action_type=f"REVIEW_{action.upper()}",
        actor_id=reviewer_id,
        field_name=field_name,
        before_value=before_masked,
        after_value=after_masked,
        details={
            "comment": comment,
            "new_document_review_status": doc_review_status,
            "new_document_processing_status": doc_processing_status,
        },
    )

    updated = get_document_record(conn, document_ref_id)
    assert updated is not None
    return updated


def get_summary_metrics(
    conn: sqlite3.Connection, owner_username: Optional[str] = None
) -> dict[str, Any]:
    """Return dashboard KPI counts and measured average CPU processing metrics."""
    where_clause = "WHERE owner_username = ?" if owner_username else ""
    params = (owner_username,) if owner_username else ()
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total_documents,
            SUM(CASE WHEN processing_status IN ('auto_approved', 'reviewed_approved') THEN 1 ELSE 0 END) AS successfully_processed,
            SUM(CASE WHEN processing_status = 'manual_review' THEN 1 ELSE 0 END) AS needs_human_review,
            SUM(CASE WHEN processing_status = 'rejected' THEN 1 ELSE 0 END) AS rejected_documents,
            AVG(processing_time_sec) AS avg_processing_time_sec,
            AVG(pages_per_minute) AS avg_pages_per_minute
        FROM documents
        {where_clause}
        """,
        params,
    ).fetchone()

    total = int(row["total_documents"] or 0)
    return {
        "total_documents": total,
        "successfully_processed": int(row["successfully_processed"] or 0),
        "needs_human_review": int(row["needs_human_review"] or 0),
        "rejected_documents": int(row["rejected_documents"] or 0),
        "avg_processing_time_sec": round(float(row["avg_processing_time_sec"] or 0.0), 4),
        "avg_pages_per_minute": round(float(row["avg_pages_per_minute"] or 0.0), 2),
    }


def get_admin_analytics(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return aggregated classification, status, and reviewer workload analytics."""
    summary = get_summary_metrics(conn)
    type_rows = conn.execute(
        """
        SELECT document_type, COUNT(*) AS count
        FROM documents
        GROUP BY document_type
        ORDER BY count DESC
        """
    ).fetchall()
    status_rows = conn.execute(
        """
        SELECT processing_status, COUNT(*) AS count
        FROM documents
        GROUP BY processing_status
        ORDER BY count DESC
        """
    ).fetchall()
    review_rows = conn.execute(
        """
        SELECT review_status, COUNT(*) AS count
        FROM documents
        GROUP BY review_status
        ORDER BY count DESC
        """
    ).fetchall()
    return {
        **summary,
        "classification_breakdown": {r["document_type"]: int(r["count"]) for r in type_rows},
        "status_breakdown": {r["processing_status"]: int(r["count"]) for r in status_rows},
        "review_breakdown": {r["review_status"]: int(r["count"]) for r in review_rows},
    }


def create_user_record(
    conn: sqlite3.Connection,
    username: str,
    role: str,
    password_hash: str,
    display_name: str = "",
) -> dict[str, Any]:
    """Create a user record in SQLite (used for customer signup and admin-managed users)."""
    clean_user = username.strip()
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO users (username, role, password_hash, display_name, is_active, created_at)
        VALUES (?, ?, ?, ?, 1, ?)
        """,
        (clean_user, role, password_hash, display_name.strip() or clean_user, now),
    )
    conn.commit()
    return {
        "username": clean_user,
        "role": role,
        "display_name": display_name.strip() or clean_user,
        "is_active": True,
        "created_at": now,
    }


def get_db_user_auth_entry(
    conn: sqlite3.Connection, username: str
) -> Optional[tuple[str, str]]:
    """Return (role, password_hash) for an active SQLite user, or None."""
    row = conn.execute(
        """
        SELECT role, password_hash, is_active
        FROM users
        WHERE username = ?
        """,
        (username.strip(),),
    ).fetchone()
    if row is None or not bool(row["is_active"]):
        return None
    return str(row["role"]), str(row["password_hash"])


def list_user_records(
    conn: sqlite3.Connection,
    configured_users: Optional[dict[str, tuple[str, str]]] = None,
) -> list[dict[str, Any]]:
    """List active/managed users without exposing password hashes."""
    doc_counts = {
        row["owner_username"]: int(row["cnt"])
        for row in conn.execute(
            "SELECT owner_username, COUNT(*) AS cnt FROM documents GROUP BY owner_username"
        ).fetchall()
    }
    users_by_name: dict[str, dict[str, Any]] = {}
    for uname, (role, _hash) in (configured_users or {}).items():
        users_by_name[uname] = {
            "username": uname,
            "role": role,
            "display_name": uname,
            "source": "env",
            "is_active": True,
            "document_count": doc_counts.get(uname, 0),
            "created_at": None,
        }
    rows = conn.execute(
        "SELECT username, role, display_name, is_active, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    for r in rows:
        uname = r["username"]
        users_by_name[uname] = {
            "username": uname,
            "role": r["role"],
            "display_name": r["display_name"] or uname,
            "source": "database",
            "is_active": bool(r["is_active"]),
            "document_count": doc_counts.get(uname, 0),
            "created_at": r["created_at"],
        }
    return list(users_by_name.values())


def set_user_active_status(
    conn: sqlite3.Connection, username: str, is_active: bool
) -> bool:
    """Enable or disable a database-managed user account."""
    cursor = conn.execute(
        "UPDATE users SET is_active = ? WHERE username = ?",
        (1 if is_active else 0, username.strip()),
    )
    conn.commit()
    return cursor.rowcount > 0
