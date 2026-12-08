"""Pydantic request and response schemas for the FastAPI backend."""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class StoredFieldSchema(BaseModel):
    """Masked field state persisted in SQLite and returned by API endpoints."""

    field_name: str
    value: Optional[str] = None
    normalized_value: Optional[str] = None
    confidence: Optional[float] = None
    bbox: Optional[list[int]] = None
    extraction_status: str
    validation_status: str
    confidence_status: str
    required: bool
    requires_review: bool
    review_action: str
    errors: list[str] = Field(default_factory=list)
    updated_at: str


class DocumentRecordSchema(BaseModel):
    """Full masked document processing record."""

    document_ref_id: str
    filename: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    page_count: int
    document_type: str
    classification_confidence: float
    classification_reasons: list[str] = Field(default_factory=list)
    processing_status: str
    review_status: str
    average_ocr_confidence: float
    processing_time_sec: float
    pages_per_minute: float
    validation_reasons: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str
    fields: dict[str, StoredFieldSchema] = Field(default_factory=dict)


class DocumentSummarySchema(BaseModel):
    """Compact document metadata for list views."""

    document_ref_id: str
    filename: str
    file_type: str
    document_type: str
    classification_confidence: float
    processing_status: str
    review_status: str
    average_ocr_confidence: float
    processing_time_sec: float
    pages_per_minute: float
    created_at: str
    updated_at: str


class PageQualityMetricSchema(BaseModel):
    """Per-page preprocessing and OCR timing telemetry."""

    page_number: int
    width: int
    height: int
    average_confidence: float
    processing_time_sec: float
    blur_score: float
    is_blurry: bool
    skew_angle_deg: float
    deskewed: bool
    enhanced: bool


class ProcessDocumentResponse(BaseModel):
    """Response returned after uploading and processing a KYC document."""

    document: DocumentRecordSchema
    page_metrics: list[PageQualityMetricSchema] = Field(default_factory=list)
    fields_requiring_review: list[str] = Field(default_factory=list)
    demo_disclaimer: str


class DocumentListResponse(BaseModel):
    """Paginated/filtered list of processed documents."""

    count: int
    documents: list[DocumentSummarySchema]


class ReviewQueueResponse(BaseModel):
    """Documents currently awaiting human review."""

    count: int
    items: list[DocumentRecordSchema]


class ReviewActionRequest(BaseModel):
    """Human reviewer decision for a single extracted field."""

    field_name: Literal["name", "date", "id_number", "address"]
    action: Literal["approved", "corrected", "rejected"]
    corrected_value: Optional[str] = Field(default=None, max_length=300)
    reviewer_id: str = Field(default="demo_reviewer_01", min_length=1, max_length=64)
    comment: str = Field(default="", max_length=300)


class ReviewActionResponse(BaseModel):
    """Updated document record after applying a reviewer decision."""

    message: str
    document: DocumentRecordSchema
    demo_disclaimer: str


class MetricsResponse(BaseModel):
    """Aggregated processing KPIs and measured CPU throughput."""

    total_documents: int
    successfully_processed: int
    needs_human_review: int
    rejected_documents: int
    avg_processing_time_sec: float
    avg_pages_per_minute: float
    demo_disclaimer: str


class AuditEventSchema(BaseModel):
    """Immutable audit log entry with masked before/after values."""

    id: int
    document_ref_id: str
    action_type: str
    actor_id: str
    field_name: Optional[str] = None
    before_value_masked: Optional[str] = None
    after_value_masked: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class AuditHistoryResponse(BaseModel):
    """Audit trail listing response."""

    count: int
    events: list[AuditEventSchema]


class HealthResponse(BaseModel):
    """Backend service health status."""

    status: str
    database: str
    ocr_engine: str
    tesseract_available: bool
    available_languages: list[str] = Field(default_factory=list)
    demo_disclaimer: str
