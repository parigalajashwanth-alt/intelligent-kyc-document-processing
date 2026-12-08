"""Human review queue UI components and document bounding-box rendering."""

import io
from typing import Any, Optional

import pandas as pd
from PIL import Image, ImageDraw
import pypdfium2 as pdfium
import streamlit as st

from app.api_client import ApiClientError, KYCApiClient


def render_preview_image_from_bytes(
    file_bytes: bytes, filename: str
) -> Optional[Image.Image]:
    """Decode JPG/PNG bytes or rasterize page 1 of a PDF for UI preview."""
    if not file_bytes:
        return None
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    try:
        if ext == "pdf":
            pdf = pdfium.PdfDocument(file_bytes)
            try:
                if len(pdf) == 0:
                    return None
                page = pdf[0]
                pil_img = page.render(scale=200.0 / 72.0).to_pil().convert("RGB")
                page.close()
                return pil_img
            finally:
                pdf.close()
        return Image.open(io.BytesIO(file_bytes)).convert("RGB")
    except Exception:
        return None


def _collect_sensitive_boxes(
    fields: dict[str, Any],
    sensitive_bboxes: Optional[list[dict[str, Any]]] = None,
) -> list[tuple[list[int], str]]:
    """Gather all sensitive ID/VID bounding boxes and their masked labels."""
    boxes: list[tuple[list[int], str]] = []
    seen: set[tuple[int, int, int, int]] = set()

    for region in sensitive_bboxes or []:
        bbox = region.get("bbox")
        if isinstance(bbox, list) and len(bbox) == 4:
            coords = [int(v) for v in bbox]
            key = tuple(coords)
            if key not in seen:
                seen.add(key)
                boxes.append((coords, str(region.get("masked_value") or "****")))

    id_field = (fields or {}).get("id_number") or {}
    id_bbox = id_field.get("bbox")
    if isinstance(id_bbox, list) and len(id_bbox) == 4:
        coords = [int(v) for v in id_bbox]
        key = tuple(coords)
        if key not in seen:
            seen.add(key)
            boxes.append((coords, str(id_field.get("value") or "****")))

    for cand in id_field.get("candidates") or []:
        cb = cand.get("bbox") if isinstance(cand, dict) else None
        if isinstance(cb, list) and len(cb) == 4:
            coords = [int(v) for v in cb]
            key = tuple(coords)
            if key not in seen:
                seen.add(key)
                boxes.append((coords, str(cand.get("value") or "****")))

    return boxes


def redact_sensitive_regions(
    base_image: Image.Image,
    fields: Optional[dict[str, Any]] = None,
    sensitive_bboxes: Optional[list[dict[str, Any]]] = None,
) -> Image.Image:
    """Physically redact sensitive ID/VID pixel regions on a preview image."""
    redacted = base_image.copy()
    draw = ImageDraw.Draw(redacted)
    for coords, masked_text in _collect_sensitive_boxes(fields or {}, sensitive_bboxes):
        x1, y1, x2, y2 = coords
        pad_x1 = max(0, x1 - 2)
        pad_y1 = max(0, y1 - 2)
        pad_x2 = min(redacted.width, x2 + 2)
        pad_y2 = min(redacted.height, y2 + 2)
        draw.rectangle([(pad_x1, pad_y1), (pad_x2, pad_y2)], fill=(15, 23, 42))
        text_y = pad_y1 + max(1, ((pad_y2 - pad_y1) - 11) // 2)
        draw.text((pad_x1 + 4, text_y), masked_text, fill=(248, 250, 252))
    return redacted


def draw_field_bounding_boxes(
    base_image: Image.Image,
    fields: dict[str, Any],
    highlight_field: Optional[str] = None,
    sensitive_bboxes: Optional[list[dict[str, Any]]] = None,
) -> Image.Image:
    """Redact sensitive ID pixels and draw OCR field bounding boxes onto a preview copy."""
    annotated = redact_sensitive_regions(
        base_image, fields=fields, sensitive_bboxes=sensitive_bboxes
    )
    draw = ImageDraw.Draw(annotated)

    for field_name, fdata in fields.items():
        bbox = fdata.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        x1, y1, x2, y2 = [int(v) for v in bbox]
        needs_review = bool(fdata.get("requires_review")) or (
            fdata.get("validation_status") in {"invalid", "ambiguous", "missing"}
        )

        if field_name == highlight_field:
            color = (15, 41, 74) if not needs_review else (198, 40, 40)
            width = 4
        elif needs_review:
            color = (217, 119, 6)
            width = 3
        else:
            color = (27, 94, 32)
            width = 2

        draw.rectangle([(x1, y1), (x2, y2)], outline=color, width=width)
        tag = f"{field_name}"
        tag_y = max(0, y1 - 18)
        draw.rectangle([(x1, tag_y), (x1 + len(tag) * 7 + 8, tag_y + 16)], fill=color)
        draw.text((x1 + 4, tag_y + 2), tag, fill=(255, 255, 255))

    return annotated


def build_fields_dataframe(fields: dict[str, Any]) -> pd.DataFrame:
    """Convert API field dictionary into a clean display DataFrame (masked only)."""
    rows: list[dict[str, Any]] = []
    for name in ("name", "date", "id_number", "address"):
        fdata = fields.get(name)
        if not fdata:
            continue
        conf = fdata.get("confidence")
        conf_display = f"{conf:.1%}" if isinstance(conf, (int, float)) else "N/A"
        bbox = fdata.get("bbox")
        rows.append(
            {
                "Field": name,
                "Extracted Value (Masked)": fdata.get("value") or "—",
                "Confidence": conf_display,
                "Validation": fdata.get("validation_status", "—"),
                "Review Needed": "Yes" if fdata.get("requires_review") else "No",
                "Review Action": fdata.get("review_action", "—"),
                "Bounding Box": str(bbox) if bbox else "—",
                "Errors": "; ".join(fdata.get("errors") or []) or "None",
            }
        )
    return pd.DataFrame(rows)


def render_review_queue_page(
    api_client: KYCApiClient,
    current_user: Optional[dict[str, Any]] = None,
) -> None:
    """Render the authenticated Human Review Queue page backed by FastAPI endpoints."""
    st.subheader("Human Review Queue (Protected Reviewer Access)")
    st.caption(
        "Documents routed here have missing mandatory fields, validation errors, "
        "ambiguous candidates, or OCR confidence below the configured threshold."
    )

    try:
        queue_resp = api_client.get_review_queue(limit=50)
    except ApiClientError as exc:
        if exc.status_code == 401:
            st.session_state.pop("auth_token", None)
            st.session_state.pop("auth_user", None)
            st.warning("Your reviewer session has expired. Please sign in again.")
            return
        st.error(f"Unable to load review queue: {exc}")
        return

    items = queue_resp.get("items", [])
    if not items:
        st.success("All caught up. There are currently no documents awaiting manual review.")
        return

    options = {
        f"{item['document_ref_id']} — {item['filename']} ({item['document_type']})": item
        for item in items
    }
    selected_label = st.selectbox("Select a document to review", list(options.keys()))
    doc = options[selected_label]
    doc_id = doc["document_ref_id"]
    fields = doc.get("fields", {})

    meta_col1, meta_col2, meta_col3, meta_col4 = st.columns(4)
    meta_col1.metric("Document Ref", doc_id)
    meta_col2.metric("Category", doc.get("document_type", "unknown"))
    meta_col3.metric(
        "Classification Conf.", f"{doc.get('classification_confidence', 0.0):.1%}"
    )
    meta_col4.metric("Review Status", doc.get("review_status", "pending_review"))

    if doc.get("validation_reasons"):
        st.warning("Routing reasons: " + " | ".join(doc["validation_reasons"]))

    review_fields = [
        name for name, fdata in fields.items() if fdata.get("requires_review")
    ]
    all_field_names = list(fields.keys())
    default_field = review_fields[0] if review_fields else (all_field_names[0] if all_field_names else "name")

    left_col, right_col = st.columns([1.1, 1.0], gap="large")

    with left_col:
        st.markdown("#### Document Preview & Bounding Boxes")
        preview_store = st.session_state.get("preview_images", {})
        cached_entry = preview_store.get(doc_id)
        if cached_entry:
            pil_img = render_preview_image_from_bytes(
                cached_entry["bytes"], cached_entry["filename"]
            )
            if pil_img is not None:
                annotated = draw_field_bounding_boxes(
                    pil_img,
                    fields,
                    highlight_field=default_field,
                    sensitive_bboxes=cached_entry.get("sensitive_bboxes"),
                )
                st.image(
                    annotated,
                    caption=(
                        "Green: valid | Amber/Red: needs review | Dark Navy: active selection"
                    ),
                    use_container_width=True,
                )
            else:
                st.info("Could not render preview for this file format.")
        else:
            st.info(
                "Document preview images are kept in browser session memory only and "
                "are not persisted in SQLite for privacy. Bounding box coordinates remain "
                "available in the field table."
            )

        st.markdown("#### Extracted & Validated Fields")
        df = build_fields_dataframe(fields)
        st.dataframe(df, use_container_width=True, hide_index=True)

    with right_col:
        st.markdown("#### Submit Reviewer Decision")
        if review_fields:
            st.info(f"Fields flagged for review: {', '.join(review_fields)}")

        with st.form(key=f"review_form_{doc_id}"):
            selected_field = st.selectbox(
                "Field to review",
                all_field_names,
                index=all_field_names.index(default_field) if default_field in all_field_names else 0,
            )
            current_fdata = fields.get(selected_field, {})
            st.write(
                f"**Current masked value:** `{current_fdata.get('value') or 'Missing'}` | "
                f"**Validation:** `{current_fdata.get('validation_status')}`"
            )

            action = st.radio(
                "Decision",
                ["approved", "corrected", "rejected"],
                horizontal=True,
            )
            corrected_value = st.text_input(
                "Corrected value (required if 'corrected' is selected)",
                placeholder="Enter synthetic corrected value...",
            )
            reviewer_label = (
                f"{current_user.get('username')} ({current_user.get('role')})"
                if current_user
                else "authenticated reviewer"
            )
            st.caption(f"Audit actor (verified by server token): `{reviewer_label}`")
            comment = st.text_area(
                "Reviewer note (optional)",
                placeholder="Reason for approval, correction, or rejection",
                height=80,
            )
            submitted = st.form_submit_button("Submit Decision", type="primary")

        if submitted:
            try:
                resp = api_client.submit_review(
                    document_id=doc_id,
                    field_name=selected_field,
                    action=action,
                    corrected_value=corrected_value if action == "corrected" else None,
                    comment=comment.strip(),
                )
                updated_doc = resp["document"]
                st.success(
                    f"{resp['message']} Updated document status: "
                    f"**{updated_doc['processing_status']}** "
                    f"(review: **{updated_doc['review_status']}**)."
                )
                st.rerun()
            except ApiClientError as exc:
                if exc.status_code == 401:
                    st.session_state.pop("auth_token", None)
                    st.session_state.pop("auth_user", None)
                    st.warning("Session expired. Please sign in again.")
                    return
                st.error(f"Review submission failed: {exc}")
