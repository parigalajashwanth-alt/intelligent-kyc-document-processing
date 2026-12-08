"""Professional BFSI Streamlit dashboard for Intelligent KYC Document Processing."""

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
    st.subheader("Operations Overview & Processing Metrics")

    try:
        metrics = api_client.get_metrics()
        docs_resp = api_client.list_documents(limit=100)
    except ApiClientError as exc:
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
            "No documents processed yet. Open 'Upload & Process' to test a synthetic KYC document."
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

    # Keep preview bytes in session state only (never written to SQLite).
    st.session_state.setdefault("preview_images", {})[doc_id] = {
        "bytes": raw_bytes,
        "filename": filename,
    }

    status_val = doc["processing_status"]
    if status_val == "auto_approved":
        st.success(f"Status: **Auto-Approved** (Ref: `{doc_id}`)")
    elif status_val == "manual_review":
        st.warning(
            f"Status: **Needs Human Review** (Ref: `{doc_id}`) — "
            f"Fields requiring review: {', '.join(result.get('fields_requiring_review') or ['classification'])}"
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
        st.markdown("#### Document Preview (Masked Pipeline)")
        pil_img = render_preview_image_from_bytes(raw_bytes, filename)
        if pil_img is not None:
            annotated = draw_field_bounding_boxes(pil_img, doc.get("fields", {}))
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


def _render_upload_page(api_client: KYCApiClient) -> None:
    st.subheader("Document Upload & Automated Processing")
    st.info(
        "Upload fictional/synthetic KYC documents only (`JPG`, `JPEG`, `PNG`, `PDF`). "
        "Sensitive ID numbers are automatically masked before storage and display."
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
        "Choose a synthetic KYC document",
        type=["jpg", "jpeg", "png", "pdf"],
    )

    if uploaded is not None and st.button("Process Uploaded Document", type="primary"):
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
                st.error(f"Document processing failed: {exc}")

    st.markdown("---")
    st.markdown("#### Or Test With Included Synthetic Samples")
    sample_files = sorted(SAMPLE_DIR.glob("*.png")) if SAMPLE_DIR.is_dir() else []
    if sample_files:
        sample_names = [p.name for p in sample_files]
        chosen_sample = st.selectbox("Select synthetic sample", sample_names)
        if st.button("Process Selected Synthetic Sample"):
            sample_path = SAMPLE_DIR / chosen_sample
            sample_bytes = sample_path.read_bytes()
            with st.spinner(f"Processing {chosen_sample} via FastAPI..."):
                try:
                    result = api_client.process_document(
                        file_bytes=sample_bytes,
                        filename=chosen_sample,
                        content_type="image/png",
                        enable_advanced_preprocessing=enable_adv,
                        confidence_threshold=conf_threshold,
                    )
                    _display_processing_result(result, sample_bytes, chosen_sample)
                except ApiClientError as exc:
                    st.error(f"Sample processing failed: {exc}")


def _render_audit_history_page(api_client: KYCApiClient) -> None:
    st.subheader("Immutable Audit History")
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
    st.sidebar.title("KYC Operations")
    api_url = st.sidebar.text_input(
        "FastAPI Backend URL",
        value=settings.api_base_url,
    ).strip()
    api_client = KYCApiClient(base_url=api_url or settings.api_base_url)

    page = st.sidebar.radio(
        "Navigation",
        [
            "Overview & Metrics",
            "Upload & Process",
            "Human Review Queue",
            "Audit History",
        ],
    )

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
            <p>BFSI Automated Document Classification, OCR Extraction, Validation & Human-in-the-Loop Review</p>
        </div>
        <div class="kyc-disclaimer">
            <strong>Demo Notice:</strong> This is a hackathon demonstration system using synthetic documents only.
            It does not perform official government identity verification or real banking KYC checks.
        </div>
        """,
        unsafe_allow_html=True,
    )

    if page == "Overview & Metrics":
        _render_overview_page(api_client)
    elif page == "Upload & Process":
        _render_upload_page(api_client)
    elif page == "Human Review Queue":
        render_review_queue_page(api_client)
    else:
        _render_audit_history_page(api_client)


if __name__ == "__main__":
    main()
