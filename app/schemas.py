"""Pydantic request and response schemas for the FastAPI backend."""

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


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
    owner_username: str = "system"
    owner_role: str = "reviewer"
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
    owner_username: str = "system"
    owner_role: str = "reviewer"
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


class SensitiveRegionSchema(BaseModel):
    """Bounding box coordinate for a sensitive identifier redacted in previews."""

    page: int = 1
    bbox: list[int]
    masked_value: str = "****"


class ProcessDocumentResponse(BaseModel):
    """Response returned after uploading and processing a KYC document."""

    document: DocumentRecordSchema
    page_metrics: list[PageQualityMetricSchema] = Field(default_factory=list)
    fields_requiring_review: list[str] = Field(default_factory=list)
    sensitive_bboxes: list[SensitiveRegionSchema] = Field(default_factory=list)
    languages_used: str = "eng"
    language_fallback_used: bool = False
    fallback_notice: Optional[str] = None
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
    comment: str = Field(default="", max_length=300)


class LoginRequest(BaseModel):
    """Credentials submitted by a private reviewer or admin."""

    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class UserInfoSchema(BaseModel):
    """Authenticated reviewer/admin identity summary."""

    username: str
    role: str
    expires_at: int


class LoginResponse(BaseModel):
    """Signed Bearer token response returned on successful authentication."""

    access_token: str
    token_type: str = "bearer"
    user: UserInfoSchema
    demo_disclaimer: str


class LogoutResponse(BaseModel):
    """Session revocation confirmation."""

    message: str


class PublicSampleItemSchema(BaseModel):
    """Safe metadata for a pre-generated fictional sample document."""

    sample_name: str
    document_type: str
    quality_tag: str
    page_count: int
    file_type: str


class PublicSampleListResponse(BaseModel):
    """List of available pre-generated fictional demo documents."""

    count: int
    samples: list[PublicSampleItemSchema]


class PublicSampleProcessRequest(BaseModel):
    """Request to run the pipeline on an allow-listed pre-generated sample."""

    sample_name: str = Field(..., min_length=1, max_length=120)
    enable_advanced_preprocessing: Optional[bool] = None
    confidence_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    languages: Optional[str] = Field(default=None, max_length=32)


class PublicDemoProcessResponse(BaseModel):
    """Isolated public demo response (never persisted to reviewer SQLite tables)."""

    sample_name: str
    document_type: str
    classification_confidence: float
    classification_reasons: list[str] = Field(default_factory=list)
    processing_status: str
    average_ocr_confidence: float
    processing_time_sec: float
    pages_per_minute: float
    validation_reasons: list[str] = Field(default_factory=list)
    fields: dict[str, Any] = Field(default_factory=dict)
    fields_requiring_review: list[str] = Field(default_factory=list)
    sensitive_bboxes: list[SensitiveRegionSchema] = Field(default_factory=list)
    page_metrics: list[PageQualityMetricSchema] = Field(default_factory=list)
    languages_used: str = "eng"
    language_fallback_used: bool = False
    fallback_notice: Optional[str] = None
    persisted_to_reviewer_db: bool = False
    demo_disclaimer: str


class RegisterRequest(BaseModel):
    """Self-registration request (strictly creates customer role only)."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=80)


class AdminCreateUserRequest(BaseModel):
    """Admin-only user creation request."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(..., min_length=10, max_length=128)
    role: Literal["customer", "reviewer"] = "reviewer"
    display_name: str = Field(default="", max_length=80)


class AdminToggleUserRequest(BaseModel):
    """Admin-only toggle for database-managed accounts."""

    is_active: bool


class UserListItemSchema(BaseModel):
    """Safe user account summary (never contains password hashes)."""

    username: str
    role: str
    display_name: str
    source: str
    is_active: bool
    document_count: int
    created_at: Optional[str] = None


class UserListResponse(BaseModel):
    """Admin-only user roster response."""

    count: int
    users: list[UserListItemSchema]


class AdminAnalyticsResponse(BaseModel):
    """Aggregated analytics for the Reviewer/Admin overview dashboard."""

    total_documents: int
    successfully_processed: int
    needs_human_review: int
    rejected_documents: int
    avg_processing_time_sec: float
    avg_pages_per_minute: float
    classification_breakdown: dict[str, int] = Field(default_factory=dict)
    status_breakdown: dict[str, int] = Field(default_factory=dict)
    review_breakdown: dict[str, int] = Field(default_factory=dict)
    demo_disclaimer: str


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
    public_demo_mode: bool = True
    auth_configured: bool = False
    demo_disclaimer: str
