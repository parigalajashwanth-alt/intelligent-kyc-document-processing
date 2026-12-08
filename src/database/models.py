"""SQLite schema definitions and typed database record models."""

from dataclasses import dataclass
from typing import Any, Optional

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_ref_id TEXT NOT NULL UNIQUE,
    owner_username TEXT NOT NULL DEFAULT 'system',
    owner_role TEXT NOT NULL DEFAULT 'reviewer',
    filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    page_count INTEGER NOT NULL,
    document_type TEXT NOT NULL,
    classification_confidence REAL NOT NULL,
    classification_reasons_json TEXT NOT NULL,
    processing_status TEXT NOT NULL,
    review_status TEXT NOT NULL,
    average_ocr_confidence REAL NOT NULL,
    processing_time_sec REAL NOT NULL,
    pages_per_minute REAL NOT NULL,
    validation_reasons_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extracted_fields (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_ref_id TEXT NOT NULL,
    field_name TEXT NOT NULL,
    masked_value TEXT,
    normalized_value TEXT,
    confidence REAL,
    bbox_json TEXT,
    extraction_status TEXT NOT NULL,
    validation_status TEXT NOT NULL,
    confidence_status TEXT NOT NULL,
    required INTEGER NOT NULL,
    requires_review INTEGER NOT NULL,
    review_action TEXT NOT NULL,
    errors_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (document_ref_id, field_name),
    FOREIGN KEY (document_ref_id)
        REFERENCES documents (document_ref_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_ref_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    field_name TEXT,
    before_value_masked TEXT,
    after_value_masked TEXT,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_status
    ON documents (processing_status, review_status);

CREATE INDEX IF NOT EXISTS idx_documents_created_at
    ON documents (created_at);

CREATE INDEX IF NOT EXISTS idx_extracted_fields_doc
    ON extracted_fields (document_ref_id);

CREATE INDEX IF NOT EXISTS idx_extracted_fields_review
    ON extracted_fields (requires_review, review_action);

CREATE INDEX IF NOT EXISTS idx_audit_logs_doc
    ON audit_logs (document_ref_id, created_at);

-- Enforce append-only immutability on historical audit records.
CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
BEFORE UPDATE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'Audit log records are append-only and cannot be modified.');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
BEFORE DELETE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'Audit log records are append-only and cannot be deleted.');
END;
"""


@dataclass(frozen=True)
class StoredFieldRecord:
    """Typed representation of one row in extracted_fields."""

    field_name: str
    masked_value: Optional[str]
    normalized_value: Optional[str]
    confidence: Optional[float]
    bbox: Optional[list[int]]
    extraction_status: str
    validation_status: str
    confidence_status: str
    required: bool
    requires_review: bool
    review_action: str
    errors: list[str]
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_name": self.field_name,
            "value": self.masked_value,
            "normalized_value": self.normalized_value,
            "confidence": self.confidence,
            "bbox": self.bbox,
            "extraction_status": self.extraction_status,
            "validation_status": self.validation_status,
            "confidence_status": self.confidence_status,
            "required": self.required,
            "requires_review": self.requires_review,
            "review_action": self.review_action,
            "errors": self.errors,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class DocumentRecord:
    """Typed representation of a processed KYC document and its stored fields."""

    document_ref_id: str
    filename: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    page_count: int
    document_type: str
    classification_confidence: float
    classification_reasons: list[str]
    processing_status: str
    review_status: str
    average_ocr_confidence: float
    processing_time_sec: float
    pages_per_minute: float
    validation_reasons: list[str]
    created_at: str
    updated_at: str
    fields: dict[str, StoredFieldRecord]
    owner_username: str = "system"
    owner_role: str = "reviewer"

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_ref_id": self.document_ref_id,
            "owner_username": self.owner_username,
            "owner_role": self.owner_role,
            "filename": self.filename,
            "file_type": self.file_type,
            "mime_type": self.mime_type,
            "file_size_bytes": self.file_size_bytes,
            "page_count": self.page_count,
            "document_type": self.document_type,
            "classification_confidence": self.classification_confidence,
            "classification_reasons": self.classification_reasons,
            "processing_status": self.processing_status,
            "review_status": self.review_status,
            "average_ocr_confidence": self.average_ocr_confidence,
            "processing_time_sec": self.processing_time_sec,
            "pages_per_minute": self.pages_per_minute,
            "validation_reasons": self.validation_reasons,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "fields": {k: v.to_dict() for k, v in self.fields.items()},
        }
