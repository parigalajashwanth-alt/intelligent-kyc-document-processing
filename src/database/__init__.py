"""SQLite database connection management and schema models."""

from src.database.db import (
    VALID_REVIEW_ACTIONS,
    apply_reviewer_action,
    create_user_record,
    get_admin_analytics,
    get_connection,
    get_db_user_auth_entry,
    get_document_record,
    get_review_queue,
    get_summary_metrics,
    init_db,
    list_documents,
    list_user_records,
    save_processing_result,
    set_user_active_status,
)
from src.database.models import DocumentRecord, SCHEMA_SQL, StoredFieldRecord

__all__ = [
    "DocumentRecord",
    "SCHEMA_SQL",
    "StoredFieldRecord",
    "VALID_REVIEW_ACTIONS",
    "apply_reviewer_action",
    "create_user_record",
    "get_admin_analytics",
    "get_connection",
    "get_db_user_auth_entry",
    "get_document_record",
    "get_review_queue",
    "get_summary_metrics",
    "init_db",
    "list_documents",
    "list_user_records",
    "save_processing_result",
    "set_user_active_status",
]
