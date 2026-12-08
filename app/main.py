"""FastAPI backend with isolated public sample demo & protected reviewer endpoints."""

from contextlib import asynccontextmanager
import io
import ipaddress
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Optional

from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from PIL import Image
import pypdfium2 as pdfium

from app.review import redact_sensitive_regions
from app.schemas import (
    AdminAnalyticsResponse,
    AdminCreateUserRequest,
    AdminToggleUserRequest,
    AuditHistoryResponse,
    DocumentListResponse,
    DocumentRecordSchema,
    HealthResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    MetricsResponse,
    PageQualityMetricSchema,
    ProcessDocumentResponse,
    PublicDemoProcessResponse,
    PublicSampleItemSchema,
    PublicSampleListResponse,
    PublicSampleProcessRequest,
    RegisterRequest,
    ReviewActionRequest,
    ReviewActionResponse,
    ReviewQueueResponse,
    UserInfoSchema,
    UserListItemSchema,
    UserListResponse,
)
from src.config import PROJECT_ROOT, Settings, get_settings
from src.database import (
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
from src.extraction import extract_document_info, find_sensitive_ocr_bboxes
from src.ocr_engine import (
    DocumentReadError,
    OCREngineError,
    get_available_ocr_languages,
    process_document_bytes,
    resolve_tesseract_cmd,
)
from src.security import (
    AuthError,
    AuthenticatedUser,
    FileSecurityError,
    SensitiveDataFilter,
    SlidingWindowRateLimiter,
    authenticate_user,
    create_access_token,
    get_audit_history,
    hash_password,
    mask_text_for_logs,
    prune_revoked_tokens,
    sanitize_fields_for_persistence,
    validate_safe_path,
    validate_uploaded_file,
    verify_access_token,
    verify_password,
)
from src.validation import DEMO_DISCLAIMER, validate_and_route_document

logger = logging.getLogger(__name__)
_BEARER_SCHEME = HTTPBearer(auto_error=False)
_SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"
_WEB_DIR = Path(__file__).resolve().parent / "web"
_NO_STORE_PREFIXES = (
    "/auth",
    "/documents",
    "/review-queue",
    "/audit-logs",
    "/metrics",
    "/process",
    "/customer",
    "/admin",
)


def _configure_logging() -> None:
    """Attach SensitiveDataFilter so logs never emit raw demo ID numbers."""
    root_logger = logging.getLogger()
    if not any(isinstance(f, SensitiveDataFilter) for f in root_logger.filters):
        root_logger.addFilter(SensitiveDataFilter())
    if not any(isinstance(f, SensitiveDataFilter) for f in logger.filters):
        logger.addFilter(SensitiveDataFilter())


_INTERNAL_PROXY_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


def _parse_valid_ip(raw_ip: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Parse an IP literal safely or return None if invalid."""
    try:
        return ipaddress.ip_address(raw_ip.strip())
    except ValueError:
        return None


def _build_trusted_proxy_networks(
    extra_cidrs: tuple[str, ...] = (),
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Combine RFC 1918/loopback proxy networks with optional configured proxy CIDRs."""
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = list(
        _INTERNAL_PROXY_NETWORKS
    )
    for raw_cidr in extra_cidrs:
        try:
            nets.append(ipaddress.ip_network(raw_cidr.strip(), strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_CIDRS entry.")
    return tuple(nets)


def _is_trusted_proxy_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    trusted_nets: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    """Return True if ip_obj belongs to a trusted internal or configured proxy CIDR."""
    return any(ip_obj in net for net in trusted_nets)


def _is_trusted_proxy_peer(
    peer_host: str,
    trusted_nets: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    """Return True only when the actual TCP peer IP is a trusted proxy network."""
    ip_obj = _parse_valid_ip(peer_host)
    if ip_obj is None:
        return False
    return _is_trusted_proxy_ip(ip_obj, trusted_nets)


def _client_key(
    request: Request,
    trust_proxy_headers: bool,
    trusted_nets: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = _INTERNAL_PROXY_NETWORKS,
) -> str:
    """Resolve client IP safely from the real TCP peer and trusted proxy headers.

    - When trust_proxy_headers is False or the immediate TCP peer is not a trusted
      proxy network, all forwarded headers are ignored to prevent IP spoofing.
    - Duplicate True-Client-IP / CF-Connecting-IP headers are ignored (ambiguous).
    - All duplicate X-Forwarded-For header lines are flattened via getlist() and
      walked right-to-left, skipping only trusted proxy CIDRs.
    """
    peer_host = str(request.client.host) if (request.client and request.client.host) else ""
    if not trust_proxy_headers or not _is_trusted_proxy_peer(peer_host, trusted_nets):
        return peer_host or "unknown_client"

    for header_name in ("true-client-ip", "cf-connecting-ip"):
        values = [v.strip() for v in request.headers.getlist(header_name) if v.strip()]
        if len(values) == 1:
            parsed = _parse_valid_ip(values[0])
            if parsed is not None:
                return str(parsed)

    xff_lines = request.headers.getlist("x-forwarded-for")
    if xff_lines:
        ips = [
            part.strip()
            for line in xff_lines
            for part in line.split(",")
            if part.strip()
        ]
        for candidate in reversed(ips):
            parsed = _parse_valid_ip(candidate)
            if parsed is not None and not _is_trusted_proxy_ip(parsed, trusted_nets):
                return str(parsed)

    return peer_host or "unknown_client"


def _enforce_rate_limit(
    limiter: SlidingWindowRateLimiter,
    request: Request,
    trust_proxy_headers: bool,
    action_label: str,
    trusted_nets: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = _INTERNAL_PROXY_NETWORKS,
) -> None:
    allowed, retry_after = limiter.check(
        _client_key(request, trust_proxy_headers, trusted_nets)
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Rate limit exceeded for {action_label}. "
                f"Please retry after {retry_after} seconds."
            ),
            headers={"Retry-After": str(retry_after)},
        )


def _load_sample_catalog(sample_dir: Path = _SAMPLE_DIR) -> dict[str, dict[str, Any]]:
    """Load the allow-listed pre-generated fictional sample metadata."""
    gt_path = sample_dir / "ground_truth.json"
    if not gt_path.is_file():
        return {}
    return json.loads(gt_path.read_text(encoding="utf-8"))


async def _read_bounded_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read uploaded bytes in chunks and stop immediately if max_bytes is exceeded."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = max_bytes / (1024 * 1024)
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Uploaded file exceeds maximum allowed size of {max_mb:.1f} MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def create_app(
    db_path: Optional[Path] = None,
    settings: Optional[Settings] = None,
    configured_users: Optional[dict[str, tuple[str, str]]] = None,
    sample_dir: Optional[Path] = None,
) -> FastAPI:
    """Create and configure the FastAPI application with hardened access boundaries."""
    app_settings = settings or get_settings()
    resolved_db_path = Path(db_path) if db_path is not None else app_settings.database_path
    resolved_sample_dir = Path(sample_dir) if sample_dir is not None else _SAMPLE_DIR
    users_map = (
        configured_users
        if configured_users is not None
        else app_settings.get_configured_users()
    )
    is_prod = app_settings.app_env == "production"
    trusted_nets = _build_trusted_proxy_networks(app_settings.trusted_proxy_cidrs)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _configure_logging()
        init_db(resolved_db_path)
        yield

    application = FastAPI(
        title="Intelligent KYC Document Processing API",
        description=(
            "Hackathon demo API with isolated pre-generated public demo samples "
            "and authenticated reviewer/admin workflows. "
            "Demo only — not official banking KYC verification."
        ),
        version="0.10.1",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    # Restrict CORS to explicit non-wildcard frontend origins.
    allowed_origins = [
        o for o in app_settings.cors_allowed_origins if not (is_prod and o == "*")
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith(_NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled server error: %s", mask_text_for_logs(type(exc).__name__))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    application.state.db_path = resolved_db_path
    application.state.settings = app_settings
    application.state.configured_users = users_map
    application.state.revoked_jtis: dict[str, int] = {}
    application.state.upload_limiter = SlidingWindowRateLimiter(
        max_requests=app_settings.public_rate_limit_requests,
        window_seconds=app_settings.public_rate_limit_window_sec,
    )
    application.state.login_limiter = SlidingWindowRateLimiter(
        max_requests=app_settings.login_rate_limit_requests,
        window_seconds=app_settings.login_rate_limit_window_sec,
    )

    def get_db() -> Iterator[sqlite3.Connection]:
        init_db(application.state.db_path)
        conn = get_connection(application.state.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def _effective_secret() -> str:
        secret = application.state.settings.session_secret_key
        if application.state.settings.app_env == "production" and len(secret) < 32:
            return ""
        return secret

    def get_current_user(
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(_BEARER_SCHEME),
    ) -> AuthenticatedUser:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required for reviewer/admin endpoints.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        secret_key = _effective_secret()
        if not secret_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication service is not configured.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        prune_revoked_tokens(application.state.revoked_jtis)
        try:
            return verify_access_token(
                token=credentials.credentials,
                secret_key=secret_key,
                revoked_jtis=application.state.revoked_jtis,
            )
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    def require_portal_user(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role not in {"customer", "reviewer", "admin"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for portal operations.",
            )
        return user

    def require_reviewer(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role not in {"reviewer", "admin"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for reviewer operations.",
            )
        return user

    def require_admin(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator privileges required.",
            )
        return user

    # ------------------------------------------------------------------
    # Public Endpoints (No Login Required; Isolated from Reviewer DB)
    # ------------------------------------------------------------------

    @application.get(
        "/health",
        response_model=HealthResponse,
        tags=["System"],
        summary="Public health check for backend, database, and OCR engine",
    )
    @application.head("/health", include_in_schema=False)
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

        auth_ready = bool(
            _effective_secret() and application.state.configured_users
        )
        return HealthResponse(
            status="ok" if tesseract_ok else "degraded",
            database="ok",
            ocr_engine=app_settings.ocr_engine,
            tesseract_available=tesseract_ok,
            available_languages=langs,
            public_demo_mode=app_settings.public_demo_mode,
            auth_configured=auth_ready,
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.get(
        "/public/samples",
        response_model=PublicSampleListResponse,
        tags=["Public Demo"],
        summary="List pre-generated fictional sample documents for public demo",
    )
    def list_public_samples() -> PublicSampleListResponse:
        catalog = _load_sample_catalog(resolved_sample_dir)
        items = []
        for sample_name, meta in sorted(catalog.items()):
            ext = Path(sample_name).suffix.lower().lstrip(".")
            items.append(
                PublicSampleItemSchema(
                    sample_name=sample_name,
                    document_type=str(meta.get("document_type", "unknown")),
                    quality_tag=str(meta.get("quality_tag", "clean")),
                    page_count=int(meta.get("page_count", 1)),
                    file_type=ext,
                )
            )
        return PublicSampleListResponse(count=len(items), samples=items)

    @application.post(
        "/public/process-sample",
        response_model=PublicDemoProcessResponse,
        tags=["Public Demo"],
        summary="Run OCR/extraction/validation on a pre-generated fictional sample (isolated)",
    )
    def process_public_sample(
        request: Request,
        payload: PublicSampleProcessRequest,
    ) -> PublicDemoProcessResponse:
        _enforce_rate_limit(
            application.state.upload_limiter,
            request,
            app_settings.trust_proxy_headers,
            action_label="public demo requests",
            trusted_nets=trusted_nets,
        )

        catalog = _load_sample_catalog(resolved_sample_dir)
        if payload.sample_name not in catalog:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested sample document is not in the public demo catalog.",
            )

        try:
            sample_path = validate_safe_path(
                resolved_sample_dir, resolved_sample_dir / payload.sample_name
            )
        except FileSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid sample name.",
            ) from exc

        if not sample_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sample document file not available.",
            )

        raw_bytes = sample_path.read_bytes()
        use_advanced = (
            app_settings.enable_advanced_preprocessing
            if payload.enable_advanced_preprocessing is None
            else payload.enable_advanced_preprocessing
        )
        threshold = (
            app_settings.confidence_threshold
            if payload.confidence_threshold is None
            else payload.confidence_threshold
        )

        try:
            ocr_result = process_document_bytes(
                file_bytes=raw_bytes,
                filename=sample_path.name,
                languages=payload.languages or app_settings.ocr_languages,
                enable_advanced_preprocessing=use_advanced,
                max_file_size_bytes=app_settings.max_file_size_bytes,
                allowed_extensions=app_settings.allowed_extensions,
            )
        except DocumentReadError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Could not process the selected sample document.",
            ) from exc
        except OCREngineError as exc:
            logger.error("OCR engine error: %s", mask_text_for_logs(str(exc)))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OCR engine is unavailable.",
            ) from exc

        extraction_result = extract_document_info(ocr_result)
        for p in ocr_result.pages:
            p.preview_image = None
        validation_result = validate_and_route_document(
            extraction_result=extraction_result,
            confidence_threshold=threshold,
            demo_id_regex=app_settings.demo_id_regex,
        )

        # Public demo runs are NEVER saved to reviewer SQLite tables.
        masked_fields = sanitize_fields_for_persistence(
            validation_result.get("fields", {})
        )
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

        return PublicDemoProcessResponse(
            sample_name=sample_path.name,
            document_type=str(validation_result.get("document_type", "unknown")),
            classification_confidence=float(
                extraction_result.get("classification_confidence") or 0.0
            ),
            classification_reasons=list(
                extraction_result.get("classification_reasons") or []
            ),
            processing_status=str(
                validation_result.get("document_status", "manual_review")
            ),
            average_ocr_confidence=ocr_result.average_confidence,
            processing_time_sec=ocr_result.total_processing_time_sec,
            pages_per_minute=ocr_result.pages_per_minute,
            validation_reasons=[
                mask_text_for_logs(str(r))
                for r in (validation_result.get("reasons") or [])
            ],
            fields=masked_fields,
            fields_requiring_review=list(
                validation_result.get("fields_requiring_review") or []
            ),
            sensitive_bboxes=[
                r
                for r in (extraction_result.get("sensitive_bboxes") or [])
                if r.get("page", 1) == 1
            ],
            page_metrics=page_metrics,
            languages_used=ocr_result.languages_used,
            language_fallback_used=ocr_result.language_fallback_used,
            fallback_notice=ocr_result.fallback_notice,
            persisted_to_reviewer_db=False,
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.get(
        "/public/samples/{sample_name}/preview",
        tags=["Public Demo"],
        summary="Render a redacted PNG preview of an allow-listed pre-generated fictional sample",
    )
    def preview_public_sample(sample_name: str) -> Response:
        catalog = _load_sample_catalog(resolved_sample_dir)
        if sample_name not in catalog:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested sample document is not in the public demo catalog.",
            )
        try:
            sample_path = validate_safe_path(
                resolved_sample_dir, resolved_sample_dir / sample_name
            )
        except FileSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid sample name.",
            ) from exc
        if not sample_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sample document file not available.",
            )

        raw_bytes = sample_path.read_bytes()
        ocr_res = process_document_bytes(
            file_bytes=raw_bytes,
            filename=sample_path.name,
            languages=app_settings.ocr_languages,
            enable_advanced_preprocessing=app_settings.enable_advanced_preprocessing,
            max_file_size_bytes=app_settings.max_file_size_bytes,
            allowed_extensions=app_settings.allowed_extensions,
        )
        page1 = ocr_res.pages[0]
        if page1.preview_image is not None:
            rgb_array = page1.preview_image[:, :, ::-1]
            pil_img = Image.fromarray(rgb_array)
        else:
            ext = sample_path.suffix.lower().lstrip(".")
            if ext == "pdf":
                pdf_doc = pdfium.PdfDocument(raw_bytes)
                try:
                    page = pdf_doc[0]
                    pil_img = page.render(scale=200.0 / 72.0).to_pil().convert("RGB")
                    page.close()
                finally:
                    pdf_doc.close()
            else:
                pil_img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")

        sensitive = [r for r in find_sensitive_ocr_bboxes(page1) if r.get("page", 1) == 1]
        pil_img = redact_sensitive_regions(pil_img, sensitive_bboxes=sensitive)
        for p in ocr_res.pages:
            p.preview_image = None

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")

    @application.get(
        "/public/benchmarks",
        tags=["Public Demo"],
        summary="Return reproducible benchmark metrics summary JSON",
    )
    def public_benchmarks() -> dict[str, Any]:
        report_path = PROJECT_ROOT / "docs" / "benchmark_report.json"
        if report_path.is_file():
            return json.loads(report_path.read_text(encoding="utf-8"))
        return {
            "status": "not_generated",
            "note": "Run `python -m datasets.benchmark` to generate docs/benchmark_report.json.",
        }

    # ------------------------------------------------------------------
    # Authentication Endpoints
    # ------------------------------------------------------------------

    @application.post(
        "/auth/login",
        response_model=LoginResponse,
        tags=["Authentication"],
        summary="Authenticate a customer, reviewer, or admin",
    )
    def login_endpoint(
        request: Request,
        payload: LoginRequest,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> LoginResponse:
        _enforce_rate_limit(
            application.state.login_limiter,
            request,
            app_settings.trust_proxy_headers,
            action_label="login attempts",
            trusted_nets=trusted_nets,
        )

        secret_key = _effective_secret()
        if not secret_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication is not configured on this server.",
            )

        db_entry = get_db_user_auth_entry(conn, payload.username)
        effective_users = dict(application.state.configured_users)
        if payload.username.strip() not in effective_users and db_entry is not None:
            effective_users[payload.username.strip()] = db_entry

        if not effective_users:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication is not configured on this server.",
            )

        auth_result = authenticate_user(
            username=payload.username,
            password=payload.password,
            configured_users=effective_users,
        )
        if auth_result is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )

        username, role = auth_result
        token, user = create_access_token(
            username=username,
            role=role,
            secret_key=secret_key,
            ttl_seconds=application.state.settings.session_ttl_seconds,
        )
        logger.info("Portal login succeeded for user=%s role=%s", username, role)
        return LoginResponse(
            access_token=token,
            user=UserInfoSchema(
                username=user.username, role=user.role, expires_at=user.exp
            ),
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.post(
        "/auth/register",
        response_model=LoginResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["Authentication"],
        summary="Register a new customer portal account (customer role only)",
    )
    def register_customer_endpoint(
        request: Request,
        payload: RegisterRequest,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> LoginResponse:
        _enforce_rate_limit(
            application.state.login_limiter,
            request,
            app_settings.trust_proxy_headers,
            action_label="account registrations",
            trusted_nets=trusted_nets,
        )

        secret_key = _effective_secret()
        if not secret_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication is not configured on this server.",
            )

        clean_username = payload.username.strip()
        if (
            clean_username in application.state.configured_users
            or get_db_user_auth_entry(conn, clean_username) is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username is already registered.",
            )
        exists_row = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (clean_username,)
        ).fetchone()
        if exists_row is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username is already registered.",
            )

        pw_hash = hash_password(payload.password)
        # Strictly hardcode role='customer'; public signup can NEVER grant admin/reviewer.
        create_user_record(
            conn=conn,
            username=clean_username,
            role="customer",
            password_hash=pw_hash,
            display_name=payload.display_name,
        )
        token, user = create_access_token(
            username=clean_username,
            role="customer",
            secret_key=secret_key,
            ttl_seconds=application.state.settings.session_ttl_seconds,
        )
        logger.info("Customer account registered user=%s", clean_username)
        return LoginResponse(
            access_token=token,
            user=UserInfoSchema(
                username=user.username, role=user.role, expires_at=user.exp
            ),
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.post(
        "/auth/logout",
        response_model=LogoutResponse,
        tags=["Authentication"],
        summary="Revoke the active session token",
    )
    def logout_endpoint(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> LogoutResponse:
        application.state.revoked_jtis[user.jti] = user.exp
        prune_revoked_tokens(application.state.revoked_jtis)
        return LogoutResponse(message="Session logged out.")

    @application.get(
        "/auth/me",
        response_model=UserInfoSchema,
        tags=["Authentication"],
        summary="Verify active customer, reviewer, or admin session",
    )
    def auth_me_endpoint(
        user: AuthenticatedUser = Depends(require_portal_user),
    ) -> UserInfoSchema:
        return UserInfoSchema(username=user.username, role=user.role, expires_at=user.exp)

    # ------------------------------------------------------------------
    # Protected Reviewer / Admin Endpoints (Server-Side Auth Required)
    # ------------------------------------------------------------------

    @application.post(
        "/process",
        response_model=ProcessDocumentResponse,
        tags=["Customer & Reviewer"],
        summary="Authorized document upload & persistence (Customer, Reviewer, or Admin)",
    )
    async def process_document_endpoint(
        request: Request,
        file: UploadFile = File(...),
        enable_advanced_preprocessing: Optional[bool] = Query(default=None),
        languages: Optional[str] = Query(default=None),
        confidence_threshold: Optional[float] = Query(default=None, ge=0.0, le=1.0),
        user: AuthenticatedUser = Depends(require_portal_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> ProcessDocumentResponse:
        _enforce_rate_limit(
            application.state.upload_limiter,
            request,
            app_settings.trust_proxy_headers,
            action_label="document uploads",
            trusted_nets=trusted_nets,
        )

        raw_bytes = await _read_bounded_upload(file, app_settings.max_file_size_bytes)
        filename = file.filename or "upload"

        try:
            upload_meta = validate_uploaded_file(
                filename=filename,
                file_bytes=raw_bytes,
                declared_mime_type=file.content_type,
                max_file_size_bytes=app_settings.max_file_size_bytes,
                allowed_extensions=app_settings.allowed_extensions,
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
            app_settings.enable_advanced_preprocessing
            if enable_advanced_preprocessing is None
            else enable_advanced_preprocessing
        )
        ocr_langs = languages or app_settings.ocr_languages
        threshold = (
            app_settings.confidence_threshold
            if confidence_threshold is None
            else confidence_threshold
        )

        try:
            ocr_result = process_document_bytes(
                file_bytes=raw_bytes,
                filename=upload_meta.safe_filename,
                languages=ocr_langs,
                enable_advanced_preprocessing=use_advanced,
                max_file_size_bytes=app_settings.max_file_size_bytes,
                allowed_extensions=app_settings.allowed_extensions,
            )
        except DocumentReadError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image or PDF could not be decoded safely.",
            )
        except OCREngineError as exc:
            logger.error("OCR engine error: %s", mask_text_for_logs(str(exc)))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OCR engine is unavailable or failed to process the document.",
            ) from exc

        extraction_result = extract_document_info(ocr_result)
        for p in ocr_result.pages:
            p.preview_image = None
        validation_result = validate_and_route_document(
            extraction_result=extraction_result,
            confidence_threshold=threshold,
            demo_id_regex=app_settings.demo_id_regex,
        )

        # Raw uploaded image bytes are never stored in SQLite or filesystem.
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
            actor_id=user.username,
            owner_username=user.username,
            owner_role=user.role,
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
            sensitive_bboxes=[
                r
                for r in (extraction_result.get("sensitive_bboxes") or [])
                if r.get("page", 1) == 1
            ],
            languages_used=ocr_result.languages_used,
            language_fallback_used=ocr_result.language_fallback_used,
            fallback_notice=ocr_result.fallback_notice,
            demo_disclaimer=DEMO_DISCLAIMER,
        )

    @application.get(
        "/documents",
        response_model=DocumentListResponse,
        tags=["Customer & Reviewer"],
        summary="List processed document records (customers see only their own records)",
    )
    def list_documents_endpoint(
        processing_status: Optional[str] = Query(default=None),
        review_status: Optional[str] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        user: AuthenticatedUser = Depends(require_portal_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> DocumentListResponse:
        owner_filter = user.username if user.role == "customer" else None
        docs = list_documents(
            conn,
            processing_status=processing_status,
            review_status=review_status,
            owner_username=owner_filter,
            limit=limit,
        )
        return DocumentListResponse(count=len(docs), documents=docs)

    @application.get(
        "/documents/{document_id}",
        response_model=DocumentRecordSchema,
        tags=["Customer & Reviewer"],
        summary="Retrieve a single masked document record (server-enforced owner isolation)",
    )
    def get_document_endpoint(
        document_id: str,
        user: AuthenticatedUser = Depends(require_portal_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> DocumentRecordSchema:
        record = get_document_record(conn, document_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document record not found.",
            )
        if user.role == "customer" and record.get("owner_username") != user.username:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: customers may only inspect their own documents.",
            )
        return DocumentRecordSchema(**record)

    @application.get(
        "/customer/metrics",
        response_model=MetricsResponse,
        tags=["Customer"],
        summary="Retrieve summary metrics scoped to the logged-in customer",
    )
    def customer_metrics_endpoint(
        user: AuthenticatedUser = Depends(require_portal_user),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> MetricsResponse:
        owner_filter = user.username if user.role == "customer" else None
        summary = get_summary_metrics(conn, owner_username=owner_filter)
        return MetricsResponse(**summary, demo_disclaimer=DEMO_DISCLAIMER)

    @application.get(
        "/review-queue",
        response_model=ReviewQueueResponse,
        tags=["Reviewer & Admin"],
        summary="Retrieve documents awaiting human review (Reviewer/Admin only)",
    )
    def review_queue_endpoint(
        limit: int = Query(default=50, ge=1, le=200),
        _user: AuthenticatedUser = Depends(require_reviewer),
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
        tags=["Reviewer & Admin"],
        summary="Approve, correct, or reject an extracted field (Reviewer/Admin only)",
    )
    def review_document_endpoint(
        document_id: str,
        payload: ReviewActionRequest,
        user: AuthenticatedUser = Depends(require_reviewer),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> ReviewActionResponse:
        try:
            updated = apply_reviewer_action(
                conn=conn,
                document_ref_id=document_id,
                field_name=payload.field_name,
                action=payload.action,
                corrected_value=payload.corrected_value,
                reviewer_id=user.username,
                comment=payload.comment,
            )
        except LookupError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document or field not found.",
            )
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
        tags=["Reviewer & Admin"],
        summary="Retrieve summary document counts and measured CPU metrics (Reviewer/Admin only)",
    )
    def metrics_endpoint(
        _user: AuthenticatedUser = Depends(require_reviewer),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> MetricsResponse:
        summary = get_summary_metrics(conn)
        return MetricsResponse(**summary, demo_disclaimer=DEMO_DISCLAIMER)

    @application.get(
        "/audit-logs",
        response_model=AuditHistoryResponse,
        tags=["Reviewer & Admin"],
        summary="Retrieve immutable masked audit trail events (Reviewer/Admin only)",
    )
    def audit_logs_endpoint(
        document_id: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        _user: AuthenticatedUser = Depends(require_reviewer),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> AuditHistoryResponse:
        events = get_audit_history(
            conn, document_ref_id=document_id, limit=limit
        )
        return AuditHistoryResponse(
            count=len(events),
            events=[e.to_dict() for e in events],
        )

    @application.get(
        "/admin/analytics",
        response_model=AdminAnalyticsResponse,
        tags=["Reviewer & Admin"],
        summary="Aggregated classification, status, and performance analytics (Reviewer/Admin only)",
    )
    def admin_analytics_endpoint(
        _user: AuthenticatedUser = Depends(require_reviewer),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> AdminAnalyticsResponse:
        analytics = get_admin_analytics(conn)
        return AdminAnalyticsResponse(**analytics, demo_disclaimer=DEMO_DISCLAIMER)

    @application.get(
        "/admin/users",
        response_model=UserListResponse,
        tags=["Admin Management"],
        summary="List configured and database user accounts without hashes (Admin only)",
    )
    def admin_list_users_endpoint(
        _admin: AuthenticatedUser = Depends(require_admin),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> UserListResponse:
        users = list_user_records(conn, application.state.configured_users)
        return UserListResponse(
            count=len(users),
            users=[UserListItemSchema(**u) for u in users],
        )

    @application.post(
        "/admin/users",
        response_model=UserListItemSchema,
        status_code=status.HTTP_201_CREATED,
        tags=["Admin Management"],
        summary="Create a customer or reviewer account (Admin only)",
    )
    def admin_create_user_endpoint(
        payload: AdminCreateUserRequest,
        admin_user: AuthenticatedUser = Depends(require_admin),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> UserListItemSchema:
        clean_username = payload.username.strip()
        if clean_username in application.state.configured_users:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username already exists in server environment configuration.",
            )
        exists = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (clean_username,)
        ).fetchone()
        if exists is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username is already registered.",
            )
        created = create_user_record(
            conn=conn,
            username=clean_username,
            role=payload.role,
            password_hash=hash_password(payload.password),
            display_name=payload.display_name,
        )
        logger.info(
            "Admin user=%s created account user=%s role=%s",
            admin_user.username,
            clean_username,
            payload.role,
        )
        return UserListItemSchema(
            username=created["username"],
            role=created["role"],
            display_name=created["display_name"],
            source="database",
            is_active=True,
            document_count=0,
            created_at=created["created_at"],
        )

    @application.patch(
        "/admin/users/{username}",
        tags=["Admin Management"],
        summary="Enable or disable a database-managed user account (Admin only)",
    )
    def admin_toggle_user_endpoint(
        username: str,
        payload: AdminToggleUserRequest,
        admin_user: AuthenticatedUser = Depends(require_admin),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict[str, Any]:
        if username == admin_user.username:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Administrators cannot deactivate their own active session account.",
            )
        updated = set_user_active_status(conn, username, payload.is_active)
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Database-managed user not found.",
            )
        return {"username": username, "is_active": payload.is_active}

    # ------------------------------------------------------------------
    # Unified Fintech Web Portal Assets & SPA Routes
    # ------------------------------------------------------------------
    if (_WEB_DIR / "index.html").is_file():
        application.mount(
            "/web-assets",
            StaticFiles(directory=str(_WEB_DIR)),
            name="web-assets",
        )

        @application.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        @application.get("/demo", include_in_schema=False)
        @application.get("/customer", include_in_schema=False)
        @application.get("/reviewer", include_in_schema=False)
        @application.get("/admin", include_in_schema=False)
        def serve_web_portal() -> FileResponse:
            return FileResponse(_WEB_DIR / "index.html")

    return application


app = create_app()
