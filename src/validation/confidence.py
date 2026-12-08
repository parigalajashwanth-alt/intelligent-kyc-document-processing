"""Confidence evaluation and document review-routing logic."""

from datetime import date
from typing import Mapping, Optional

from src.config import get_settings
from src.validation.rules import (
    ALL_FIELDS,
    FieldRuleResult,
    validate_fields,
)

DEMO_DISCLAIMER = (
    "Demo validation system only. Passing checks do not represent official "
    "banking KYC verification or government identity authentication."
)


def evaluate_confidence_and_routing(
    extraction_result: dict,
    rule_results: Mapping[str, FieldRuleResult],
    cross_field_errors: list[str],
    confidence_threshold: Optional[float] = None,
    is_unsupported_or_unreadable: bool = False,
    rejection_reason: Optional[str] = None,
) -> dict:
    """Combine rule validation and real OCR confidences to route a document.

    Possible document_status values:
    - "rejected": clearly invalid/unsupported/unreadable input (never due to low confidence alone)
    - "manual_review": missing mandatory field, invalid value, ambiguous field, or low confidence
    - "auto_approved": all required checks passed and confidence meets threshold
    """
    threshold = (
        get_settings().confidence_threshold
        if confidence_threshold is None
        else float(confidence_threshold)
    )
    document_type = str(extraction_result.get("document_type", "unknown")).lower()
    cls_conf = float(extraction_result.get("classification_confidence") or 0.0)
    cls_ambiguous = bool(extraction_result.get("classification_is_ambiguous", False))
    raw_fields = extraction_result.get("fields", {})

    if is_unsupported_or_unreadable:
        reason = rejection_reason or "Unsupported, corrupted, or unreadable document input."
        return {
            "document_type": document_type,
            "document_status": "rejected",
            "review_required": False,
            "confidence_threshold": threshold,
            "fields": {},
            "fields_requiring_review": [],
            "low_confidence_fields": [],
            "ambiguous_fields": [],
            "missing_mandatory_fields": [],
            "invalid_fields": [],
            "cross_field_errors": [],
            "reasons": [reason],
            "demo_disclaimer": DEMO_DISCLAIMER,
        }

    # If OCR yielded zero usable text and no fields at all, treat as unreadable/rejected.
    all_missing = all(
        raw_fields.get(f, {}).get("status", "missing") == "missing" for f in ALL_FIELDS
    )
    if document_type == "unknown" and cls_conf == 0.0 and all_missing:
        return {
            "document_type": document_type,
            "document_status": "rejected",
            "review_required": False,
            "confidence_threshold": threshold,
            "fields": {},
            "fields_requiring_review": [],
            "low_confidence_fields": [],
            "ambiguous_fields": [],
            "missing_mandatory_fields": list(ALL_FIELDS),
            "invalid_fields": [],
            "cross_field_errors": [],
            "reasons": ["No readable text could be extracted from the document."],
            "demo_disclaimer": DEMO_DISCLAIMER,
        }

    fields_output: dict[str, dict] = {}
    fields_requiring_review: list[str] = []
    low_confidence_fields: list[str] = []
    ambiguous_fields: list[str] = []
    missing_mandatory_fields: list[str] = []
    invalid_fields: list[str] = []
    reasons: list[str] = []

    for field_name in ALL_FIELDS:
        raw_field = raw_fields.get(field_name, {})
        rule_res = rule_results[field_name]
        ext_status = raw_field.get("status", "missing")
        actual_conf = raw_field.get("confidence")

        if ext_status == "extracted" and actual_conf is not None:
            conf_ok = float(actual_conf) >= threshold
            confidence_status = "ok" if conf_ok else "low"
            if not conf_ok:
                low_confidence_fields.append(field_name)
        elif ext_status == "extracted" and actual_conf is None:
            confidence_status = "unavailable"
        else:
            confidence_status = "not_applicable"

        requires_review = False
        field_errors = list(rule_res.errors)

        if rule_res.validation_status == "missing":
            missing_mandatory_fields.append(field_name)
            requires_review = True
        elif rule_res.validation_status == "ambiguous":
            ambiguous_fields.append(field_name)
            requires_review = True
        elif rule_res.validation_status == "invalid":
            invalid_fields.append(field_name)
            requires_review = True

        # A required field with confidence below threshold (or missing confidence) enters review.
        if (
            ext_status == "extracted"
            and rule_res.required
            and confidence_status in {"low", "unavailable"}
        ):
            requires_review = True
            field_errors.append(
                f"Confidence ({actual_conf}) is below threshold ({threshold:.2f})."
            )

        if (
            field_name == "date"
            and raw_field.get("matched_label") == "year_of_birth"
            and rule_res.validation_status == "valid"
        ):
            requires_review = True
            field_errors.append(
                "Partial date (Year of Birth only); human verification required."
            )

        if requires_review:
            fields_requiring_review.append(field_name)

        fields_output[field_name] = {
            "value": raw_field.get("value"),
            "confidence": actual_conf,
            "bbox": raw_field.get("bbox"),
            "extraction_status": ext_status,
            "validation_status": rule_res.validation_status,
            "confidence_status": confidence_status,
            "required": rule_res.required,
            "requires_review": requires_review,
            "errors": field_errors,
            "normalized_value": rule_res.normalized_value,
        }
        if raw_field.get("candidates"):
            fields_output[field_name]["candidates"] = raw_field["candidates"]

    if document_type == "unknown":
        reasons.append("Document category could not be determined reliably.")
    elif cls_ambiguous:
        reasons.append("Document classification is ambiguous between categories.")

    if missing_mandatory_fields:
        reasons.append(
            f"Missing mandatory field(s): {', '.join(missing_mandatory_fields)}."
        )
    if ambiguous_fields:
        reasons.append(f"Ambiguous field(s): {', '.join(ambiguous_fields)}.")
    if invalid_fields:
        reasons.append(f"Validation failed for field(s): {', '.join(invalid_fields)}.")
    if low_confidence_fields:
        reasons.append(
            f"Low-confidence field(s) below {threshold:.2f}: {', '.join(low_confidence_fields)}."
        )
    reasons.extend(cross_field_errors)

    lang_fallback = bool(extraction_result.get("language_fallback_used", False))
    fallback_notice = extraction_result.get("fallback_notice")
    if lang_fallback:
        reasons.append(
            str(
                fallback_notice
                or "Requested OCR language pack unavailable; fell back to English OCR — human review required."
            )
        )

    needs_review = bool(
        fields_requiring_review
        or cross_field_errors
        or document_type == "unknown"
        or cls_ambiguous
        or lang_fallback
    )

    document_status = "manual_review" if needs_review else "auto_approved"
    if not needs_review:
        reasons.append("All mandatory demo checks and confidence thresholds passed.")

    return {
        "document_type": document_type,
        "document_status": document_status,
        "review_required": needs_review,
        "confidence_threshold": threshold,
        "fields": fields_output,
        "fields_requiring_review": fields_requiring_review,
        "low_confidence_fields": low_confidence_fields,
        "ambiguous_fields": ambiguous_fields,
        "missing_mandatory_fields": missing_mandatory_fields,
        "invalid_fields": invalid_fields,
        "cross_field_errors": cross_field_errors,
        "reasons": reasons,
        "language_fallback_used": lang_fallback,
        "demo_disclaimer": DEMO_DISCLAIMER,
    }


def validate_and_route_document(
    extraction_result: dict,
    confidence_threshold: Optional[float] = None,
    demo_id_regex: Optional[str] = None,
    required_fields_by_type: Optional[Mapping[str, tuple[str, ...]]] = None,
    reference_today: Optional[date] = None,
) -> dict:
    """Validate extracted fields and decide auto_approved, manual_review, or rejected."""
    rule_results, cross_errors = validate_fields(
        extraction_result=extraction_result,
        demo_id_regex=demo_id_regex,
        required_fields_by_type=required_fields_by_type,
        reference_today=reference_today,
    )
    return evaluate_confidence_and_routing(
        extraction_result=extraction_result,
        rule_results=rule_results,
        cross_field_errors=cross_errors,
        confidence_threshold=confidence_threshold,
    )
