"""Sensitive data masking utilities for UI display, storage, and safe logging."""

from copy import deepcopy
import logging
import re
from typing import Any, Optional

# Matches demo IDs, 16-digit VIDs, 12-digit Aadhaar-like IDs, and PAN-like IDs so logs/errors never leak raw tokens.
_SENSITIVE_ID_PATTERNS = (
    re.compile(r"(?<!\d)\d{4}[\s\-]\d{4}[\s\-]\d{4}[\s\-]\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{16}(?!\d)"),
    re.compile(r"(?<!\d)\d{4}[\s\-]\d{4}[\s\-]\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{12}(?!\d)"),
    re.compile(r"\b(?:KYC|DEMO|UID|IDN)-?[A-Z0-9]{4,12}\b", re.IGNORECASE),
    re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
)


def mask_id_number(value: Optional[str], visible_end: int = 4) -> Optional[str]:
    """Mask an identity number so only trailing characters remain visible.

    Examples:
        "KYC-104829"          -> "******4829"
        "9012 3456 7890"      -> "**** **** 7890"
        "9012 3456 7890 1234" -> "**** **** **** 1234"
        "ABCD"                -> "**CD"
        None                  -> None
    """
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return ""

    if re.fullmatch(r"[\d\*]{4}(?:[\s\-][\d\*]{4}){1,2}[\s\-]\d{4}", cleaned):
        parts = re.split(r"([\s\-])", cleaned)
        masked_parts = [
            "*" * len(p) if (i < len(parts) - 1 and re.fullmatch(r"[\d\*]+", p)) else p
            for i, p in enumerate(parts)
        ]
        return "".join(masked_parts)

    length = len(cleaned)
    if length <= 2:
        return "*" * length
    if length <= 5:
        keep = 2
    else:
        keep = max(1, min(visible_end, length // 2))

    masked_prefix = "*" * (length - keep)
    return f"{masked_prefix}{cleaned[-keep:]}"


def mask_address(value: Optional[str]) -> Optional[str]:
    """Mask street-level address details while keeping coarse region context."""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return ""
    if "," in cleaned:
        _, tail = cleaned.rsplit(",", 1)
        tail_clean = tail.strip()
        if tail_clean:
            return f"***, {tail_clean}"
    return "[MASKED_ADDRESS]"


def mask_field_value(field_name: str, value: Optional[str]) -> Optional[str]:
    """Mask a field value according to its sensitivity category."""
    if value is None:
        return None
    if field_name == "id_number":
        return mask_id_number(value)
    return str(value)


def mask_text_for_logs(text: str) -> str:
    """Scrub recognizable demo IDs, 12-digit IDs, and 16-digit VIDs from log/error strings."""
    if not text:
        return ""
    scrubbed = str(text)
    for pat in _SENSITIVE_ID_PATTERNS:
        scrubbed = pat.sub(
            lambda m: mask_id_number(m.group(0)) or "****",
            scrubbed,
        )
    return scrubbed


def sanitize_fields_for_persistence(fields: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of extracted/validated fields with ID numbers masked.

    Raw ID numbers (including ambiguous candidate lists) and any ID tokens inside
    errors/reasons are masked before writing to SQLite or returning API payloads.
    """
    sanitized = deepcopy(fields)
    for fname, fdata in sanitized.items():
        if not isinstance(fdata, dict):
            continue
        if isinstance(fdata.get("errors"), list):
            fdata["errors"] = [mask_text_for_logs(str(e)) for e in fdata["errors"]]
        if isinstance(fdata.get("reason"), str):
            fdata["reason"] = mask_text_for_logs(fdata["reason"])
        if fname != "id_number":
            if isinstance(fdata.get("value"), str):
                fdata["value"] = mask_text_for_logs(fdata["value"])
            if isinstance(fdata.get("normalized_value"), str):
                fdata["normalized_value"] = mask_text_for_logs(fdata["normalized_value"])

    id_field = sanitized.get("id_number")
    if isinstance(id_field, dict):
        if id_field.get("value"):
            id_field["value"] = mask_id_number(str(id_field["value"]))
        if id_field.get("normalized_value"):
            id_field["normalized_value"] = mask_id_number(
                str(id_field["normalized_value"])
            )
        candidates = id_field.get("candidates")
        if isinstance(candidates, list):
            for cand in candidates:
                if isinstance(cand, dict) and cand.get("value"):
                    cand["value"] = mask_id_number(str(cand["value"]))
    return sanitized


class SensitiveDataFilter(logging.Filter):
    """Logging filter that masks ID patterns before log records are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_text_for_logs(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    mask_text_for_logs(arg) if isinstance(arg, str) else arg
                    for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: mask_text_for_logs(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True
