"""Append-only audit logging with automatic masking of sensitive values."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import sqlite3
from typing import Any, Optional

from src.security.masking import mask_field_value, mask_text_for_logs


@dataclass(frozen=True)
class AuditEvent:
    """Single immutable audit trail entry."""

    id: int
    document_ref_id: str
    action_type: str
    actor_id: str
    field_name: Optional[str]
    before_value_masked: Optional[str]
    after_value_masked: Optional[str]
    details: dict[str, Any]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "document_ref_id": self.document_ref_id,
            "action_type": self.action_type,
            "actor_id": self.actor_id,
            "field_name": self.field_name,
            "before_value_masked": self.before_value_masked,
            "after_value_masked": self.after_value_masked,
            "details": self.details,
            "created_at": self.created_at,
        }


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _sanitize_details(details: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Mask any sensitive ID patterns inside audit detail dictionaries."""
    if not details:
        return {}
    cleaned: dict[str, Any] = {}
    for key, val in details.items():
        if isinstance(val, str):
            cleaned[key] = mask_text_for_logs(val)
        elif isinstance(val, list):
            cleaned[key] = [
                mask_text_for_logs(item) if isinstance(item, str) else item
                for item in val
            ]
        else:
            cleaned[key] = val
    return cleaned


def record_audit_event(
    conn: sqlite3.Connection,
    document_ref_id: str,
    action_type: str,
    actor_id: str = "system",
    field_name: Optional[str] = None,
    before_value: Optional[str] = None,
    after_value: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> int:
    """Insert an immutable audit log entry using parameterized SQL.

    Sensitive fields (such as id_number) are masked before persisting.
    """
    masked_before = (
        mask_field_value(field_name, before_value)
        if field_name
        else (mask_text_for_logs(before_value) if before_value else None)
    )
    masked_after = (
        mask_field_value(field_name, after_value)
        if field_name
        else (mask_text_for_logs(after_value) if after_value else None)
    )
    safe_details = _sanitize_details(details)
    timestamp = utc_now_iso()

    cursor = conn.execute(
        """
        INSERT INTO audit_logs (
            document_ref_id,
            action_type,
            actor_id,
            field_name,
            before_value_masked,
            after_value_masked,
            details_json,
            created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            document_ref_id,
            action_type,
            actor_id,
            field_name,
            masked_before,
            masked_after,
            json.dumps(safe_details),
            timestamp,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_audit_history(
    conn: sqlite3.Connection,
    document_ref_id: Optional[str] = None,
    limit: int = 100,
) -> list[AuditEvent]:
    """Retrieve audit events ordered newest-first using parameterized SQL."""
    if document_ref_id:
        rows = conn.execute(
            """
            SELECT id, document_ref_id, action_type, actor_id, field_name,
                   before_value_masked, after_value_masked, details_json, created_at
            FROM audit_logs
            WHERE document_ref_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (document_ref_id, int(limit)),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, document_ref_id, action_type, actor_id, field_name,
                   before_value_masked, after_value_masked, details_json, created_at
            FROM audit_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()

    events: list[AuditEvent] = []
    for row in rows:
        events.append(
            AuditEvent(
                id=int(row["id"]),
                document_ref_id=row["document_ref_id"],
                action_type=row["action_type"],
                actor_id=row["actor_id"],
                field_name=row["field_name"],
                before_value_masked=row["before_value_masked"],
                after_value_masked=row["after_value_masked"],
                details=json.loads(row["details_json"] or "{}"),
                created_at=row["created_at"],
            )
        )
    return events
