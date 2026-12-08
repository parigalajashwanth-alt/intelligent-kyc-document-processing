"""Professional BFSI Streamlit dashboard with Public Demo and Private Reviewer modes."""

from pathlib import Path
import sys
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import pandas as pd
import streamlit as st

from app.api_client import ApiClientError, KYCApiClient
from app.review import (
    build_fields_dataframe,
    draw_field_bounding_boxes,
    render_preview_image_from_bytes,
    render_review_queue_page,
)
from src.config import PROJECT_ROOT, get_settings

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"

_BFSI_CSS = """
<style>
    .stApp {
        background-color: #F4F6F9;
        color: #16243B;
    }
    [data-testid="stSidebar"] {
        background-color: #0F294A;
        color: #FFFFFF;
    }
    [data-testid="stSidebar"] * {
        color: #F4F6F9;
    }
    .kyc-banner {
        background-color: #0F294A;
        color: #FFFFFF;
        padding: 1.1rem 1.4rem;
        border-radius: 8px;
        border-left: 6px solid #3B82F6;
        margin-bottom: 1rem;
    }
    .kyc-banner h1 {
        margin: 0;
        font-size: 1.55rem;
        color: #FFFFFF;
    }
    .kyc-banner p {
        margin: 0.35rem 0 0 0;
        font-size: 0.9rem;
        color: #DCE6F2;
    }
    .kyc-disclaimer {
        background-color: #EBF2FA;
        border: 1px solid #BFD3EC;
        color: #0F294A;
        padding: 0.7rem 1rem;
        border-radius: 6px;
        font-size: 0.88rem;
        margin-bottom: 1rem;
    }
    .kpi-card {
        background-color: #FFFFFF;
        border: 1px solid #DCE3EC;
        border-top: 4px solid #0F294A;
        border-radius: 8px;
        padding: 0.9rem 1rem;
    }
    .kpi-label {
        font-size: 0.82rem;
        color: #526581;
        text-transform: uppercase;
        letter-spacing: 0.03em;
    }
    .kpi-value {
        font-size: 1.7rem;
        font-weight: 700;
        color: #0F294A;
        margin-top: 0.25rem;
    }
</style>
"""


def _resolve_backend_connection(
    app_env: str,
    default_env_url: str,
    secrets_mapping: Any = None,
) -> tuple[str, bool]:
    """Return (resolved_api_url, is_locked) so public visitors cannot trigger SSRF."""
    secret_url = ""
    if secrets_mapping is not None:
        try:
            raw_secret = secrets_mapping.get("API_BASE_URL")
            if raw_secret:
                secret_url = str(raw_secret).strip()
        except Exception:
            secret_url = ""
    if secret_url:
        return secret_url.rstrip("/"), True

    resolved = default_env_url.strip().rstrip("/")
    is_locked = app_env.strip().lower() == "production"
    return resolved, is_locked


def _handle_auth_expiry(exc: ApiClientError) -> bool:
    """Clear expired/revoked session token if backend returns HTTP 401."""
    if exc.status_code == 401:
        st.session_state.pop("auth_token", None)
        st.session_state.pop("auth_user", None)
        st.warning("Your reviewer session expired or was signed out. Please log in again.")
        return True
    return False


def _render_kpi_card(label: str, value: str | int) -> None:
    st.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{label}</div>
            <div class="kpi-value">{value}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_overview_page(api_client: KYCApiClient) -> None:
    st.subheader("Operations Overview & Administrative Metrics (Protected)")

    try:
        metrics = api_client.get_metrics()
        docs_resp = api_client.list_documents(limit=100)
    except ApiClientError as exc:
        if _handle_auth_expiry(exc):
            return
        st.error(f"Could not load dashboard metrics from backend: {exc}")
        return

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        _render_kpi_card("Total Documents", metrics["total_documents"])
    with c2:
        _render_kpi_card("Successfully Processed", metrics["successfully_processed"])
    with c3:
        _render_kpi_card("Pending Human Review", metrics["needs_human_review"])
    with c4:
        _render_kpi_card("Rejected Documents", metrics["rejected_documents"])

    st.markdown("")
    p1, p2 = st.columns(2)
    p1.metric(
        "Measured Avg. Processing Time / Doc",
        f"{metrics['avg_processing_time_sec']:.3f} s",
    )
    p2.metric(
        "Measured CPU Throughput",
        f"{metrics['avg_pages_per_minute']:.1f} pages/min",
    )

    documents = docs_resp.get("documents", [])
    if not documents:
        st.info(
            "No documents processed yet. Open 'Reviewer Upload & Process' to test a synthetic KYC document."
        )
        return

    df_docs = pd.DataFrame(documents)
    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        st.markdown("#### Processing Status Breakdown")
        status_counts = df_docs["processing_status"].value_counts()
        st.bar_chart(status_counts, color="#0F294A")

    with chart_col2:
        st.markdown("#### Document Category Distribution")
        type_counts = df_docs["document_type"].value_counts()
        st.bar_chart(type_counts, color="#2563EB")

    st.markdown("#### Recent Document Activity")
    display_cols = [
        "document_ref_id",
        "filename",
        "document_type",
        "classification_confidence",
        "processing_status",
        "review_status",
        "average_ocr_confidence",
        "processing_time_sec",
        "created_at",
    ]
    available_cols = [c for c in display_cols if c in df_docs.columns]
    st.dataframe(df_docs[available_cols], use_container_width=True, hide_index=True)


def _display_processing_result(
    result: dict[str, Any], raw_bytes: bytes, filename: str
) -> None:
    doc = result["document"]
    doc_id = doc["document_ref_id"]

    # Keep preview bytes in browser session memory only (never stored in SQLite).
    st.session_state.setdefault("preview_images", {})[doc_id] = {
        "bytes": raw_bytes,
        "filename": filename,
        "sensitive_bboxes": result.get("sensitive_bboxes", []),
    }

    status_val = doc["processing_status"]
    if status_val == "auto_approved":
        st.success(f"Status: **Auto-Approved** (Ref: `{doc_id}`)")
    elif status_val == "manual_review":
        st.warning(
            f"Status: **Needs Human Review** (Ref: `{doc_id}`) — "
            f"Fields flagged: {', '.join(result.get('fields_requiring_review') or ['classification'])}. "
            "An authenticated reviewer must handle this in the Human Review Queue."
        )
    else:
        st.error(f"Status: **Rejected** (Ref: `{doc_id}`)")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Document Type", doc["document_type"])
    m2.metric("Classification Conf.", f"{doc['classification_confidence']:.1%}")
    m3.metric("Avg. OCR Conf.", f"{doc['average_ocr_confidence']:.1%}")
    m4.metric("Processing Time", f"{doc['processing_time_sec']:.3f} s")

    left, right = st.columns([1.0, 1.15], gap="large")
    with left:
        st.markdown("#### Document Preview (Session Memory Only)")
        pil_img = render_preview_image_from_bytes(raw_bytes, filename)
        if pil_img is not None:
            annotated = draw_field_bounding_boxes(
                pil_img,
                doc.get("fields", {}),
                sensitive_bboxes=result.get("sensitive_bboxes"),
            )
            st.image(
                annotated,
                caption="Green: valid | Amber/Red: flagged for review",
                use_container_width=True,
            )

    with right:
        st.markdown("#### Extracted Fields (ID Numbers Masked)")
        df_fields = build_fields_dataframe(doc.get("fields", {}))
        st.dataframe(df_fields, use_container_width=True, hide_index=True)
        if doc.get("classification_reasons"):
            st.caption(
                "Classification signals: " + ", ".join(doc["classification_reasons"])
            )
        if doc.get("validation_reasons"):
            st.caption("Validation notes: " + " | ".join(doc["validation_reasons"]))


def _display_public_sample_result(
    result: dict[str, Any], raw_bytes: bytes, filename: str
) -> None:
    status_val = result["processing_status"]
    if status_val == "auto_approved":
        st.success(f"Status: **Auto-Approved** (Isolated Demo — Sample: `{filename}`)")
    elif status_val == "manual_review":
        st.warning(
            f"Status: **Needs Human Review** (Isolated Demo — Sample: `{filename}`) — "
            f"Fields flagged: {', '.join(result.get('fields_requiring_review') or ['classification'])}."
        )
    else:
        st.error(f"Status: **Rejected** (Isolated Demo — Sample: `{filename}`)")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Document Type", result["document_type"])
    m2.metric("Classification Conf.", f"{result['classification_confidence']:.1%}")
    m3.metric("Avg. OCR Conf.", f"{result['average_ocr_confidence']:.1%}")
    m4.metric("Processing Time", f"{result['processing_time_sec']:.3f} s")

    left, right = st.columns([1.0, 1.15], gap="large")
    with left:
        st.markdown("#### Fictional Sample Preview (Isolated)")
        pil_img = render_preview_image_from_bytes(raw_bytes, filename)
        if pil_img is not None:
            annotated = draw_field_bounding_boxes(
                pil_img,
                result.get("fields", {}),
                sensitive_bboxes=result.get("sensitive_bboxes"),
            )
            st.image(
                annotated,
                caption="Green: valid | Amber/Red: flagged for review",
                use_container_width=True,
            )

    with right:
        st.markdown("#### Extracted Fields (ID Numbers Masked)")
        df_fields = build_fields_dataframe(result.get("fields", {}))
        st.dataframe(df_fields, use_container_width=True, hide_index=True)
        if result.get("classification_reasons"):
            st.caption(
                "Classification signals: " + ", ".join(result["classification_reasons"])
            )
        if result.get("validation_reasons"):
            st.caption("Validation notes: " + " | ".join(result["validation_reasons"]))


def _render_public_sample_demo_page(api_client: KYCApiClient) -> None:
    st.subheader("Public Synthetic Demo — Pre-Generated Fictional Samples")
    st.info(
        "For security and privacy, public visitors test the live OCR, classification, "
        "extraction, and validation pipeline using **pre-generated fictional samples only**. "
        "Demo runs are isolated and never saved to reviewer records."
    )

    with st.expander("Processing Options", expanded=False):
        enable_adv = st.checkbox("Enable OpenCV deskew & contrast enhancement", value=True)
        conf_threshold = st.slider(
            "Confidence threshold for auto-approval",
            min_value=0.50,
            max_value=0.95,
            value=0.75,
            step=0.05,
        )

    try:
        samples_resp = api_client.list_public_samples()
        samples = samples_resp.get("samples", [])
    except ApiClientError as exc:
        st.error(f"Could not load public demo catalog from backend: {exc}")
        return

    if not samples:
        st.warning("No pre-generated sample documents available.")
        return

    sample_labels = {
        f"{item['sample_name']} ({item['document_type']}, {item['quality_tag']})": item[
            "sample_name"
        ]
        for item in samples
    }
    chosen_label = st.selectbox("Select a pre-generated fictional sample", list(sample_labels.keys()))
    chosen_sample = sample_labels[chosen_label]

    if st.button("Run Demo Processing", type="primary"):
        sample_path = SAMPLE_DIR / chosen_sample
        sample_bytes = sample_path.read_bytes() if sample_path.is_file() else b""
        with st.spinner(f"Processing fictional sample '{chosen_sample}' via FastAPI..."):
            try:
                result = api_client.process_public_sample(
                    sample_name=chosen_sample,
                    enable_advanced_preprocessing=enable_adv,
                    confidence_threshold=conf_threshold,
                )
                _display_public_sample_result(result, sample_bytes, chosen_sample)
            except ApiClientError as exc:
                st.error(f"Demo processing failed: {exc}")


def _render_upload_page(api_client: KYCApiClient) -> None:
    st.subheader("Authenticated Reviewer Upload & Processing")
    st.info(
        "Authorized reviewers may upload synthetic/authorized test documents (`JPG`, `JPEG`, `PNG`, `PDF`). "
        "Raw images are never stored permanently and sensitive ID numbers are masked before database storage."
    )

    with st.expander("Processing Options", expanded=False):
        enable_adv = st.checkbox("Enable OpenCV deskew & contrast enhancement", value=True)
        conf_threshold = st.slider(
            "Confidence threshold for auto-approval",
            min_value=0.50,
            max_value=0.95,
            value=0.75,
            step=0.05,
        )

    uploaded = st.file_uploader(
        "Choose a document",
        type=["jpg", "jpeg", "png", "pdf"],
    )

    if uploaded is not None and st.button("Process & Save Record", type="primary"):
        file_bytes = uploaded.getvalue()
        content_type = uploaded.type or "application/octet-stream"
        with st.spinner("Running preprocessing, Tesseract OCR, extraction, and validation..."):
            try:
                result = api_client.process_document(
                    file_bytes=file_bytes,
                    filename=uploaded.name,
                    content_type=content_type,
                    enable_advanced_preprocessing=enable_adv,
                    confidence_threshold=conf_threshold,
                )
                _display_processing_result(result, file_bytes, uploaded.name)
            except ApiClientError as exc:
                if _handle_auth_expiry(exc):
                    return
                st.error(f"Document processing failed: {exc}")


def _render_login_page(api_client: KYCApiClient) -> None:
    st.subheader("Private Reviewer / Admin Sign-In")
    st.caption(
        "Review queue decisions, audit logs, and administrative metrics require "
        "server-side authentication."
    )

    with st.form("reviewer_login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign In", type="primary")

    if submitted:
        try:
            resp = api_client.login(username=username.strip(), password=password)
            st.session_state["auth_token"] = resp["access_token"]
            st.session_state["auth_user"] = resp["user"]
            st.success(
                f"Signed in as **{resp['user']['username']}** ({resp['user']['role']})."
            )
            st.rerun()
        except ApiClientError as exc:
            st.error(f"Sign-in failed: {exc}")


def _render_audit_history_page(api_client: KYCApiClient) -> None:
    st.subheader("Immutable Audit History (Protected)")
    st.caption(
        "Every automated decision and human reviewer change is recorded with "
        "masked before/after values. Raw identity numbers are never logged."
    )

    doc_filter = st.text_input(
        "Filter by Document Ref ID (optional)",
        placeholder="e.g., doc_a1b2c3d4e5f6",
    ).strip()

    try:
        audit_resp = api_client.get_audit_logs(
            document_id=doc_filter or None, limit=100
        )
    except ApiClientError as exc:
        if _handle_auth_expiry(exc):
            return
        st.error(f"Unable to load audit logs: {exc}")
        return

    events = audit_resp.get("events", [])
    if not events:
        st.info("No audit events found for the current filter.")
        return

    rows = []
    for ev in events:
        rows.append(
            {
                "Event ID": ev["id"],
                "Timestamp (UTC)": ev["created_at"],
                "Document Ref": ev["document_ref_id"],
                "Action": ev["action_type"],
                "Actor / Reviewer": ev["actor_id"],
                "Field": ev.get("field_name") or "—",
                "Before (Masked)": ev.get("before_value_masked") or "—",
                "After (Masked)": ev.get("after_value_masked") or "—",
                "Details": str(ev.get("details") or {}),
            }
        )
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(
        page_title="Intelligent KYC Document Processing",
        page_icon="🏦",
        layout="wide",
    )
    st.markdown(_BFSI_CSS, unsafe_allow_html=True)

    settings = get_settings()
    try:
        secrets_map = st.secrets
    except Exception:
        secrets_map = None
    default_api_url, backend_locked = _resolve_backend_connection(
        app_env=settings.app_env,
        default_env_url=settings.api_base_url,
        secrets_mapping=secrets_map,
    )

    st.sidebar.title("KYC Operations")
    if backend_locked:
        api_url = default_api_url
        st.sidebar.caption("Backend Connection: Locked (Server Configured)")
    else:
        api_url = st.sidebar.text_input(
            "FastAPI Backend URL",
            value=default_api_url,
        ).strip()

    auth_token = st.session_state.get("auth_token")
    auth_user = st.session_state.get("auth_user")
    api_client = KYCApiClient(
        base_url=api_url or default_api_url,
        timeout_sec=45.0,
        token=auth_token,
    )

    if auth_token and auth_user:
        st.sidebar.success(
            f"Signed in: {auth_user.get('username')} ({auth_user.get('role')})"
        )
        if st.sidebar.button("Sign Out"):
            try:
                api_client.logout()
            except ApiClientError:
                pass
            st.session_state.pop("auth_token", None)
            st.session_state.pop("auth_user", None)
            st.rerun()

        nav_options = [
            "Public Synthetic Demo",
            "Reviewer Upload & Process",
            "Overview & Metrics",
            "Human Review Queue",
            "Audit History",
        ]
    else:
        st.sidebar.info("Access Level: Public Demo Visitor")
        nav_options = [
            "Public Synthetic Demo",
            "Reviewer Login",
        ]

    page = st.sidebar.radio("Navigation", nav_options)

    st.sidebar.markdown("---")
    try:
        health = api_client.get_health()
        st.sidebar.success(
            f"Backend: {health.get('status', 'ok').upper()} | OCR: {health.get('ocr_engine')}"
        )
    except ApiClientError:
        st.sidebar.error("Backend: Disconnected")

    st.markdown(
        """
        <div class="kyc-banner">
            <h1>Intelligent KYC Document Processing</h1>
            <p>BFSI Public Synthetic Demo & Protected Human-in-the-Loop Review</p>
        </div>
        <div class="kyc-disclaimer">
            <strong>Demo & Privacy Notice:</strong> Public demo mode uses pre-generated fictional documents only.
            Raw uploaded images are never stored permanently, sensitive ID numbers are masked, and
            this application does not perform official banking or government KYC verification.
        </div>
        """,
        unsafe_allow_html=True,
    )

    if page == "Public Synthetic Demo":
        _render_public_sample_demo_page(api_client)
    elif page == "Reviewer Upload & Process":
        _render_upload_page(api_client)
    elif page == "Reviewer Login":
        _render_login_page(api_client)
    elif page == "Overview & Metrics":
        _render_overview_page(api_client)
    elif page == "Human Review Queue":
        render_review_queue_page(api_client, current_user=auth_user)
    else:
        _render_audit_history_page(api_client)


if __name__ == "__main__":
    main()
