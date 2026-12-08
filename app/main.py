"""FastAPI backend connecting OCR, classification, extraction, validation, and SQLite."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sqlite3
from typing import Iterator, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status

from app.schemas import (
    AuditHistoryResponse,
    DocumentListResponse,
    DocumentRecordSchema,
    HealthResponse,
    MetricsResponse,
    PageQualityMetricSchema,
    ProcessDocumentResponse,
    ReviewActionRequest,
    ReviewActionResponse,
    ReviewQueueResponse,
)
from src.config import get_settings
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
from src.ocr_engine import (
    DocumentReadError,
    OCREngineError,
    get_available_ocr_languages,
    process_document_bytes,
    resolve_tesseract_cmd,
)
from src.security import (
    FileSecurityError,
    SensitiveDataFilter,
    get_audit_history,
    mask_text_for_logs,
    validate_uploaded_file,
)
from src.validation import DEMO_DISCLAIMER, validate_and_route_document

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    """Attach SensitiveDataFilter so logs never emit raw demo ID numbers."""
    root_logger = logging.getLogger()
    if not any(isinstance(f, SensitiveDataFilter) for f in root_logger.filters):
        root_logger.addFilter(SensitiveDataFilter())
    if not any(isinstance(f, SensitiveDataFilter) for f in logger.filters):
        logger.addFilter(SensitiveDataFilter())


def create_app(db_path: Optional[Path] = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    resolved_db_path = Path(db_path) if db_path is not None else settings.database_path

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _configure_logging()
        init_db(resolved_db_path)
        yield

    application = FastAPI(
        title="Intelligent KYC Document Processing API",
        description=(
            "Hackathon demo API for OCR, classification, structured field extraction, "
            "validation, human-in-the-loop review, and audit logging. "
            "Demo only — not official banking KYC verification."
        ),
        version="0.6.0",
        lifespan=lifespan,
    )
    application.state.db_path = resolved_db_path
    application.state.settings = settings

    def get_db() -> Iterator[sqlite3.Connection]:
        init_db(application.state.db_path)
        conn = get_connection(application.state.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @application.get(
        "/health",
        response_model=HealthResponse,
        tags=["System"],
        summary="Check backend, database, and OCR engine health",
    )
    def health_check(conn: sqlite3.Connection = Depends(get_db)) -> HealthResponse:
        conn.execute("SELECT 1").fetchone()
        tesseract_ok = False
        langs: list[str] = []
        try:
            resolve_tesseract_cmd()
            langs = get_available_ocr_languages()
            tesseract_ok = True
        except OCREngineError:
            tesseract_ok = False

        return HealthResponse(
            status="ok" if tesseract_ok else "degraded",
            database="ok",
            ocr_engine=settings.ocr_engine,
            tesseract_available=tesseract_ok,
            available_languages=langs,
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.post(
        "/process",
        response_model=ProcessDocumentResponse,
        tags=["Documents"],
        summary="Upload and process a KYC document (JPG, JPEG, PNG, PDF)",
    )
    async def process_document_endpoint(
        file: UploadFile = File(...),
        enable_advanced_preprocessing: Optional[bool] = Query(default=None),
        languages: Optional[str] = Query(default=None),
        confidence_threshold: Optional[float] = Query(default=None, ge=0.0, le=1.0),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> ProcessDocumentResponse:
        raw_bytes = await file.read()
        filename = file.filename or "upload"

        try:
            upload_meta = validate_uploaded_file(
                filename=filename,
                file_bytes=raw_bytes,
                declared_mime_type=file.content_type,
                max_file_size_bytes=settings.max_file_size_bytes,
                allowed_extensions=settings.allowed_extensions,
            )
        except FileSecurityError as exc:
            msg = str(exc)
            status_code = (
                status.HTTP_413_CONTENT_TOO_LARGE
                if "exceeds limit" in msg
                else status.HTTP_400_BAD_REQUEST
            )
            raise HTTPException(status_code=status_code, detail=msg) from exc

        use_advanced = (
            settings.enable_advanced_preprocessing
            if enable_advanced_preprocessing is None
            else enable_advanced_preprocessing
        )
        ocr_langs = languages or settings.ocr_languages
        threshold = (
            settings.confidence_threshold
            if confidence_threshold is None
            else confidence_threshold
        )

        try:
            ocr_result = process_document_bytes(
                file_bytes=raw_bytes,
                filename=upload_meta.safe_filename,
                languages=ocr_langs,
                enable_advanced_preprocessing=use_advanced,
                max_file_size_bytes=settings.max_file_size_bytes,
                allowed_extensions=settings.allowed_extensions,
            )
        except DocumentReadError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=mask_text_for_logs(str(exc)),
            ) from exc
        except OCREngineError as exc:
            logger.error("OCR engine error: %s", mask_text_for_logs(str(exc)))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OCR engine is unavailable or failed to process the document.",
            ) from exc

        extraction_result = extract_document_info(ocr_result)
        validation_result = validate_and_route_document(
            extraction_result=extraction_result,
            confidence_threshold=threshold,
            demo_id_regex=settings.demo_id_regex,
        )

        doc_ref_id = save_processing_result(
            conn=conn,
            filename=upload_meta.safe_filename,
            file_type=upload_meta.extension,
            mime_type=upload_meta.mime_type,
            file_size_bytes=upload_meta.size_bytes,
            page_count=ocr_result.page_count,
            average_ocr_confidence=ocr_result.average_confidence,
            processing_time_sec=ocr_result.total_processing_time_sec,
            pages_per_minute=ocr_result.pages_per_minute,
            extraction_result=extraction_result,
            validation_result=validation_result,
        )

        stored_doc = get_document_record(conn, doc_ref_id)
        assert stored_doc is not None

        page_metrics = [
            PageQualityMetricSchema(
                page_number=p.page_number,
                width=p.width,
                height=p.height,
                average_confidence=p.average_confidence,
                processing_time_sec=p.processing_time_sec,
                blur_score=p.blur_score,
                is_blurry=p.is_blurry,
                skew_angle_deg=p.skew_angle_deg,
                deskewed=p.deskewed,
                enhanced=p.enhanced,
            )
            for p in ocr_result.pages
        ]

        return ProcessDocumentResponse(
            document=DocumentRecordSchema(**stored_doc),
            page_metrics=page_metrics,
            fields_requiring_review=validation_result.get(
                "fields_requiring_review", []
            ),
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.get(
        "/documents",
        response_model=DocumentListResponse,
        tags=["Documents"],
        summary="List processed document records",
    )
    def list_documents_endpoint(
        processing_status: Optional[str] = Query(default=None),
        review_status: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> DocumentListResponse:
        docs = list_documents(
            conn,
            processing_status=processing_status,
            review_status=review_status,
            limit=limit,
        )
        return DocumentListResponse(count=len(docs), documents=docs)

    @application.get(
        "/documents/{document_id}",
        response_model=DocumentRecordSchema,
        tags=["Documents"],
        summary="Retrieve a single masked document record",
    )
    def get_document_endpoint(
        document_id: str,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> DocumentRecordSchema:
        record = get_document_record(conn, document_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document '{document_id}' not found.",
            )
        return DocumentRecordSchema(**record)

    @application.get(
        "/review-queue",
        response_model=ReviewQueueResponse,
        tags=["Human Review"],
        summary="Retrieve documents awaiting human review",
    )
    def review_queue_endpoint(
        limit: int = Query(default=50, ge=1, le=200),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> ReviewQueueResponse:
        items = get_review_queue(conn, limit=limit)
        return ReviewQueueResponse(
            count=len(items),
            items=[DocumentRecordSchema(**item) for item in items],
        )

    @application.post(
        "/documents/{document_id}/review",
        response_model=ReviewActionResponse,
        tags=["Human Review"],
        summary="Approve, correct, or reject an extracted field",
    )
    def review_document_endpoint(
        document_id: str,
        payload: ReviewActionRequest,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> ReviewActionResponse:
        try:
            updated = apply_reviewer_action(
                conn=conn,
                document_ref_id=document_id,
                field_name=payload.field_name,
                action=payload.action,
                corrected_value=payload.corrected_value,
                reviewer_id=payload.reviewer_id,
                comment=payload.comment,
            )
        except LookupError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=mask_text_for_logs(str(exc)),
            ) from exc

        return ReviewActionResponse(
            message=f"Field '{payload.field_name}' marked as '{payload.action}'.",
            document=DocumentRecordSchema(**updated),
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.get(
        "/metrics",
        response_model=MetricsResponse,
        tags=["Metrics"],
        summary="Retrieve summary document counts and measured CPU metrics",
    )
    def metrics_endpoint(
        conn: sqlite3.Connection = Depends(get_db),
    ) -> MetricsResponse:
        summary = get_summary_metrics(conn)
        return MetricsResponse(**summary, demo_disclaimer=DEMO_DISCLAIMER)

    @application.get(
        "/audit-logs",
        response_model=AuditHistoryResponse,
        tags=["Audit"],
        summary="Retrieve immutable masked audit trail events",
    )
    def audit_logs_endpoint(
        document_id: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> AuditHistoryResponse:
        events = get_audit_history(
            conn, document_ref_id=document_id, limit=limit
        )
        return AuditHistoryResponse(
            count=len(events),
            events=[e.to_dict() for e in events],
        )

    return application


app = create_app()
