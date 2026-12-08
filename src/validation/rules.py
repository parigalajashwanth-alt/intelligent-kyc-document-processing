"""Configurable demo validation rules for extracted KYC fields."""

from dataclasses import dataclass, field
from datetime import date, datetime
import re
from typing import Mapping, Optional

from src.config import get_settings

ALL_FIELDS = ("name", "date", "id_number", "address")

# Configurable mandatory fields per document category.
DEFAULT_REQUIRED_FIELDS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "form": ("name", "date", "id_number", "address"),
    "id_card": ("name", "date", "id_number"),
    "receipt": ("date", "address"),
    "letter": ("name", "date", "address"),
    "unknown": ("name", "date", "id_number", "address"),
}

_PLACEHOLDER_VALUES = {"", "n/a", "na", "none", "null", "nil", "unknown", "-", "--"}

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%m-%y",
    "%d/%m/%y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d %Y",
    "%B %d %Y",
    "%b %d, %Y",
    "%B %d, %Y",
)

_DOB_LABEL_RE = re.compile(r"\b(?:dob|date\s+of\s+birth|birth)\b", re.IGNORECASE)


@dataclass(frozen=True)
class FieldRuleResult:
    """Validation outcome for a single extracted field."""

    field_name: str
    required: bool
    validation_status: str  # "valid", "invalid", "missing", "optional_missing", "ambiguous"
    errors: list[str] = field(default_factory=list)
    normalized_value: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "field_name": self.field_name,
            "required": self.required,
            "validation_status": self.validation_status,
            "errors": self.errors,
            "normalized_value": self.normalized_value,
        }


def get_required_fields_for_type(
    document_type: str,
    custom_rules: Optional[Mapping[str, tuple[str, ...]]] = None,
) -> tuple[str, ...]:
    """Return the mandatory fields configured for a document category."""
    rules = custom_rules or DEFAULT_REQUIRED_FIELDS_BY_TYPE
    doc_key = (document_type or "unknown").lower()
    return rules.get(doc_key, rules.get("unknown", ALL_FIELDS))


def validate_name(value: str) -> tuple[bool, list[str], Optional[str]]:
    """Validate an extracted personal name."""
    cleaned = re.sub(r"\s+", " ", (value or "").strip())
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return False, ["Name is empty or a placeholder value."], None
    if len(cleaned) < 2 or len(cleaned) > 100:
        return False, ["Name must be between 2 and 100 characters."], None
    if any(ch.isdigit() for ch in cleaned):
        return False, ["Name must not contain numeric digits."], None
    alpha_count = sum(1 for ch in cleaned if ch.isalpha())
    if alpha_count < 2:
        return False, ["Name must contain at least 2 alphabetic characters."], None
    return True, [], cleaned


def parse_date_string(value: str) -> Optional[date]:
    """Parse common date formats and verify calendar validity."""
    cleaned = re.sub(r"\s+", " ", (value or "").strip())
    if not cleaned:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def validate_date(
    value: str,
    matched_label: Optional[str] = None,
    reference_today: Optional[date] = None,
) -> tuple[bool, list[str], Optional[str]]:
    """Validate date format, calendar validity, and basic DOB sanity."""
    cleaned = (value or "").strip()
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return False, ["Date is empty or a placeholder value."], None

    if matched_label == "year_of_birth" and re.fullmatch(r"(?:19|20)\d{2}", cleaned):
        year_num = int(cleaned)
        today = reference_today or date.today()
        if 1900 <= year_num <= today.year:
            return True, [], cleaned
        return False, [f"Year of birth {year_num} is outside valid bounds."], None

    parsed = parse_date_string(cleaned)
    if parsed is None:
        return (
            False,
            [f"Invalid or unsupported calendar date: '{cleaned}'."],
            None,
        )

    if parsed.year < 1900 or parsed.year > 2100:
        return (
            False,
            [f"Date year {parsed.year} is outside valid demo bounds (1900-2100)."],
            None,
        )

    today = reference_today or date.today()
    if matched_label and _DOB_LABEL_RE.search(matched_label) and parsed > today:
        return (
            False,
            ["Date of birth cannot be in the future."],
            None,
        )

    return True, [], parsed.isoformat()


def validate_id_number(
    value: str,
    demo_id_regex: Optional[str] = None,
) -> tuple[bool, list[str], Optional[str]]:
    """Validate an extracted demo ID, synthetic 12-digit ID, or 16-digit VID.

    Note: This checks syntax only and is not official Aadhaar or KYC verification.
    """
    cleaned = re.sub(r"\s+", " ", (value or "").strip().upper())
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return False, ["ID number is empty or a placeholder value."], None

    if demo_id_regex is not None:
        if not re.fullmatch(demo_id_regex, cleaned):
            return (
                False,
                [f"ID number does not match configured demo format ({demo_id_regex})."],
                None,
            )
        return True, [], cleaned

    default_pattern = get_settings().demo_id_regex
    if re.fullmatch(default_pattern, cleaned):
        return True, [], cleaned

    if re.fullmatch(r"\d{4}[\s\-]?\d{4}[\s\-]?\d{4}(?:[\s\-]?\d{4})?", cleaned):
        digits = re.sub(r"\D", "", cleaned)
        if len(set(digits)) <= 1:
            return False, ["ID number cannot consist of a single repeated digit."], None
        grouped = " ".join(digits[i : i + 4] for i in range(0, len(digits), 4))
        return True, [], grouped

    return (
        False,
        [f"ID number does not match configured demo format ({default_pattern}) or 12/16-digit synthetic ID."],
        None,
    )


def validate_address(value: str) -> tuple[bool, list[str], Optional[str]]:
    """Validate an extracted postal/street address."""
    cleaned = re.sub(r"\s+", " ", (value or "").strip(" ,"))
    if cleaned.lower() in _PLACEHOLDER_VALUES:
        return False, ["Address is empty or a placeholder value."], None
    if len(cleaned) < 8:
        return False, ["Address is too short (minimum 8 characters)."], None
    if len(cleaned.split()) < 2:
        return False, ["Address must contain at least 2 words."], None
    alpha_count = sum(1 for ch in cleaned if ch.isalpha())
    if alpha_count < 4:
        return False, ["Address must contain readable alphabetic text."], None
    return True, [], cleaned


def check_cross_field_consistency(
    fields: Mapping[str, dict],
    document_type: str,
) -> list[str]:
    """Run basic cross-field consistency checks across extracted values."""
    errors: list[str] = []
    name_val = (fields.get("name", {}).get("value") or "").strip().lower()
    id_val = (fields.get("id_number", {}).get("value") or "").strip().lower()
    addr_val = (fields.get("address", {}).get("value") or "").strip().lower()

    if name_val and id_val and name_val == id_val:
        errors.append("Inconsistent fields: name and id_number have identical values.")
    if name_val and addr_val and name_val == addr_val:
        errors.append("Inconsistent fields: name and address have identical values.")
    if id_val and addr_val and id_val == addr_val:
        errors.append("Inconsistent fields: id_number and address have identical values.")

    if document_type == "receipt" and id_val:
        # Extra safety check: receipts should not normally carry an identity ID.
        if id_val.startswith(("rcp", "inv", "bill")):
            errors.append("Receipt/invoice number should not be stored as identity ID.")

    return errors


def validate_fields(
    extraction_result: dict,
    demo_id_regex: Optional[str] = None,
    required_fields_by_type: Optional[Mapping[str, tuple[str, ...]]] = None,
    reference_today: Optional[date] = None,
) -> tuple[dict[str, FieldRuleResult], list[str]]:
    """Validate all extracted fields and cross-field rules for a document."""
    document_type = str(extraction_result.get("document_type", "unknown")).lower()
    required_fields = set(
        get_required_fields_for_type(document_type, required_fields_by_type)
    )
    raw_fields = extraction_result.get("fields", {})

    results: dict[str, FieldRuleResult] = {}
    for field_name in ALL_FIELDS:
        is_required = field_name in required_fields
        field_data = raw_fields.get(field_name, {})
        ext_status = field_data.get("status", "missing")
        value = field_data.get("value")
        matched_label = field_data.get("matched_label")

        if ext_status == "ambiguous":
            results[field_name] = FieldRuleResult(
                field_name=field_name,
                required=is_required,
                validation_status="ambiguous",
                errors=[
                    field_data.get("reason")
                    or f"Multiple candidate values found for '{field_name}'."
                ],
            )
            continue

        if ext_status == "missing" or value is None or not str(value).strip():
            if is_required:
                results[field_name] = FieldRuleResult(
                    field_name=field_name,
                    required=True,
                    validation_status="missing",
                    errors=[f"Mandatory field '{field_name}' is missing for {document_type}."],
                )
            else:
                results[field_name] = FieldRuleResult(
                    field_name=field_name,
                    required=False,
                    validation_status="optional_missing",
                    errors=[],
                )
            continue

        text_val = str(value)
        if field_name == "name":
            ok, errs, norm = validate_name(text_val)
        elif field_name == "date":
            ok, errs, norm = validate_date(
                text_val, matched_label=matched_label, reference_today=reference_today
            )
        elif field_name == "id_number":
            ok, errs, norm = validate_id_number(text_val, demo_id_regex=demo_id_regex)
        elif field_name == "address":
            ok, errs, norm = validate_address(text_val)
        else:
            ok, errs, norm = True, [], text_val.strip()

        results[field_name] = FieldRuleResult(
            field_name=field_name,
            required=is_required,
            validation_status="valid" if ok else "invalid",
            errors=errs,
            normalized_value=norm,
        )

    cross_errors = check_cross_field_consistency(raw_fields, document_type)
    return results, cross_errors
