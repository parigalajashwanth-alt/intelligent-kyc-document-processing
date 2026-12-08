"""Sensitive data masking utilities for UI display, storage, and safe logging."""

from copy import deepcopy
import logging
import re
from typing import Any, Optional

# Matches common demo/synthetic ID patterns so logs never leak full ID tokens.
_SENSITIVE_ID_PATTERN = re.compile(
    r"\b(?:KYC|DEMO|UID|IDN)-?[0-9]{4,10}\b",
    re.IGNORECASE,
)


def mask_id_number(value: Optional[str], visible_end: int = 4) -> Optional[str]:
    """Mask an identity number so only trailing characters remain visible.

    Examples:
        "KYC-104829" -> "******4829"
        "ABCD"       -> "**CD"
        None         -> None
    """
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return ""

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
    """Scrub recognizable demo ID patterns from log strings."""
    if not text:
        return ""
    return _SENSITIVE_ID_PATTERN.sub(
        lambda m: mask_id_number(m.group(0)) or "***",
        str(text),
    )


def sanitize_fields_for_persistence(fields: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of extracted/validated fields with ID numbers masked.

    Raw ID numbers (including ambiguous candidate lists) are masked before
    writing to SQLite or returning masked display payloads.
    """
    sanitized = deepcopy(fields)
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
