"""Explainable regex and layout-aware field extractor built on Phase 2 OCR."""

from dataclasses import dataclass, field
import re
from typing import Optional

from src.extraction.classifier import ClassificationResult, classify_document
from src.ocr_engine.ocr import DocumentOCRResult, OCRLine, OCRWord, PageOCRResult

TARGET_FIELDS = ("name", "date", "id_number", "address")

# Labels that indicate a new field has started (stops multi-line address capture).
_ANY_FIELD_LABEL_RE = re.compile(
    r"^\s*(?:"
    r"full\s+name|applicant\s+name|customer\s+name|cardholder\s+name|holder\s+name|"
    r"account\s+holder|name|date\s+of\s+birth|dob|application\s+date|issue\s+date|"
    r"issued\s+on|receipt\s+date|invoice\s+date|valid\s+thru|valid\s+until|expiry\s+date|"
    r"date|id\s+number|id\s+no\.?|identity\s+number|identity\s+no\.?|kyc\s+id|"
    r"kyc\s+number|demo\s+id|customer\s+id|card\s+number|card\s+no\.?|document\s+no\.?|"
    r"application\s+no\.?|application\s+number|receipt\s+no\.?|invoice\s+no\.?|"
    r"bill\s+no\.?|order\s+no\.?|phone|mobile|tel|email|signature|declaration|"
    r"item|description|product|service|amount|price|payment\s+method|subject|reference|"
    r"total|subtotal|grand\s+total|tax|gst|vat|gender|sex|male|female|transgender|"
    r"nationality|blood\s+group|vid|virtual\s+id|enrol(?:l)?ment(?:\s+no\.?)?|"
    r"year\s+of\s+birth|yob|download\s+date|helpdesk|your\s+aadhaar\s+no\.?|"
    r"sincerely|regards|yours\s+sincerely|yours\s+faithfully|dear|"
    r"పూర్తి\s+పేరు|పేరు|పుట్టిన\s+తేదీ|పుట్టిన\s+సంవత్సరం|తేదీ|గుర్తింపు\s+సంఖ్య|ఐడి\s+సంఖ్య|"
    r"నివాస\s+చిరునామా|చిరునామా|సంతకం|విషయం|ఆధార్|విఐడి|పురుషుడు|స్త్రీ"
    r")(?:\b|(?=\s*[/:\-]))",
    re.IGNORECASE,
)

# Name label patterns (English + Telugu, including bilingual "A / B:" labels).
_NAME_LABEL_RE = re.compile(
    r"^\s*(?P<label>(?:full\s+name|applicant\s+name|customer\s+name|cardholder\s+name|"
    r"holder\s+name|account\s+holder|name\s+of\s+applicant|name|"
    r"పూర్తి\s+పేరు|దరఖాస్తుదారు\s+పేరు|పేరు)"
    r"(?:\s*/\s*(?:full\s+name|name|పూర్తి\s+పేరు|పేరు))?)"
    r"\s*[:\-]\s*(?P<value>.+?)\s*$",
    re.IGNORECASE,
)
_DEAR_NAME_RE = re.compile(
    r"^\s*(?P<label>dear)\s+(?P<value>[A-Za-z][A-Za-z.\s]{2,45}?)[,:]?\s*$",
    re.IGNORECASE,
)
_CLOSING_RE = re.compile(
    r"^\s*(?:yours\s+sincerely|yours\s+faithfully|sincerely|best\s+regards|"
    r"warm\s+regards|kind\s+regards|regards)\s*,?\s*$",
    re.IGNORECASE,
)
_GENERIC_GREETINGS = {
    "sir",
    "madam",
    "sir/madam",
    "customer",
    "valued customer",
    "applicant",
    "user",
    "team",
    "all",
}
_NON_PERSON_SIGNATURE_WORDS = {
    "team",
    "support",
    "bank",
    "department",
    "desk",
    "office",
    "manager",
    "service",
    "services",
    "operations",
    "authority",
}

# Date label and date format patterns (English + Telugu, including bilingual labels).
_DATE_LABEL_RE = re.compile(
    r"^\s*(?P<label>(?:application\s+date|date\s+of\s+birth|dob|issue\s+date|"
    r"issued\s+on|receipt\s+date|invoice\s+date|dated|date|"
    r"పుట్టిన\s+తేదీ|దరఖాస్తు\s+తేదీ|తేదీ)"
    r"(?:\s*/\s*(?:date\s+of\s+birth|dob|date|పుట్టిన\s+తేదీ|తేదీ))?)"
    r"\s*[:\-]?\s*(?P<value>.+?)\s*$",
    re.IGNORECASE,
)
_YOB_LABEL_RE = re.compile(
    r"(?:year\s+of\s+birth|yob|పుట్టిన\s+సంవత్సరం)(?:\s*/\s*(?:year\s+of\s+birth|yob|పుట్టిన\s+సంవత్సరం))?\s*[:\-]?\s*(?P<year>(?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_EXPIRY_DATE_LINE_RE = re.compile(
    r"\b(?:valid\s+thru|valid\s+until|expiry\s+date|expires\s+on|download\s+date|print\s+date)\b",
    re.IGNORECASE,
)
_DATE_VALUE_RE = re.compile(
    r"(?P<date>"
    r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b|"
    r"\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b|"
    r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*,?\s+\d{4}\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b"
    r")",
    re.IGNORECASE,
)

# Identity ID label patterns vs non-identity number exclusions.
_BLOCKED_ID_LINE_RE = re.compile(
    r"\b(?:receipt\s+(?:no|num|number|id)|invoice\s+(?:no|num|number|id)|"
    r"bill\s+(?:no|num|number)|order\s+(?:no|num|number|id)|"
    r"transaction\s+(?:no|id)|txn\s+(?:no|id)|application\s+(?:no|num|number)|"
    r"enrol(?:l)?ment\s+(?:no|num|number)|"
    r"gstin|tax\s+id|phone|mobile|tel|fax|pin\s*code|postal\s*code|zip|helpdesk)\b",
    re.IGNORECASE,
)
_ID_LABEL_RE = re.compile(
    r"^\s*(?P<label>(?:identity\s+number|identity\s+no\.?|id\s+number|id\s+no\.?|"
    r"kyc\s+id|kyc\s+number|kyc\s+no\.?|demo\s+id|customer\s+id|"
    r"card\s+number|card\s+no\.?|document\s+id|document\s+no\.?|"
    r"your\s+aadhaar\s+no\.?|aadhaar\s+(?:no\.?|number)|"
    r"member\s+id|applicant\s+id|uid|"
    r"గుర్తింపు\s+సంఖ్య|ఐడి\s+సంఖ్య|డెమో\s+ఐడి|కార్డు\s+సంఖ్య|ఆధార్\s+సంఖ్య)"
    r"(?:\s*/\s*(?:id\s+no\.?|id\s+number|uid|గుర్తింపు\s+సంఖ్య|ఆధార్\s+సంఖ్య))?)"
    r"\s*[:\-]?\s*(?P<value>(?:\d{4}[\s\-]+\d{4}[\s\-]+\d{4}(?:[\s\-]+\d{4})?|[A-Z0-9][A-Z0-9\-/]{3,24}))\b",
    re.IGNORECASE,
)
_VID_LABEL_RE = re.compile(
    r"\b(?P<label>vid|virtual\s+id|విఐడి)\s*[:\-]?\s*(?P<value>\d{4}[\s\-]+\d{4}[\s\-]+\d{4}[\s\-]+\d{4}|\d{16})\b",
    re.IGNORECASE,
)
_AADHAAR_LIKE_ID_RE = re.compile(
    r"(?<!\d)(?P<value>\d{4}[\s\-]+\d{4}[\s\-]+\d{4})(?![\s\-]*\d)"
)
_VID_16_RE = re.compile(
    r"(?<!\d)(?P<value>\d{4}[\s\-]+\d{4}[\s\-]+\d{4}[\s\-]+\d{4})(?!\d)"
)
_PREFIXED_DEMO_ID_RE = re.compile(
    r"\b(?P<value>(?:KYC|DEMO|UID|IDN)-[A-Z0-9]{4,12}|(?:KYC|DEMO)[0-9]{4,10})\b"
)

# Address patterns (English + Telugu, including bilingual labels and C/O, S/O, D/O, W/O).
_ADDRESS_LABEL_RE = re.compile(
    r"^\s*(?P<label>(?:residential\s+address|permanent\s+address|current\s+address|"
    r"mailing\s+address|correspondence\s+address|billing\s+address|"
    r"street\s+address|address|location|నివాస\s+చిరునామా|చిరునామా)"
    r"(?:\s*/\s*(?:address|location|నివాస\s+చిరునామా|చిరునామా))?)"
    r"\s*[:\-]\s*(?P<value>.*?)\s*$",
    re.IGNORECASE,
)
_CARE_OF_RE = re.compile(
    r"^\s*(?:[CSDW]/O|కేరాఫ్)\s*[:\-]?\s*\S+",
    re.IGNORECASE,
)
_STREET_HINT_RE = re.compile(
    r"\b(?:street|st\.?|road|rd\.?|avenue|ave\.?|lane|ln\.?|nagar|colony|sector|blvd|park|dist|state|mandal|village)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FieldCandidate:
    """Single candidate extraction backed by real OCR words."""

    value: str
    confidence: float
    bbox: list[int]  # [x1, y1, x2, y2]
    page: int
    label: str
    is_labeled: bool

    def to_dict(self) -> dict:
        return {
            "value": self.value,
            "confidence": self.confidence,
            "bbox": self.bbox,
            "page": self.page,
            "label": self.label,
        }


@dataclass(frozen=True)
class ExtractedField:
    """Final extraction result for one schema field."""

    value: Optional[str]
    confidence: Optional[float]
    bbox: Optional[list[int]]
    status: str  # "extracted", "ambiguous", or "missing"
    page: Optional[int] = None
    matched_label: Optional[str] = None
    candidates: list[FieldCandidate] = field(default_factory=list)
    reason: Optional[str] = None

    def to_dict(self) -> dict:
        payload: dict = {
            "value": self.value,
            "confidence": self.confidence,
            "bbox": self.bbox,
            "status": self.status,
        }
        if self.page is not None:
            payload["page"] = self.page
        if self.matched_label is not None:
            payload["matched_label"] = self.matched_label
        if self.candidates:
            payload["candidates"] = [c.to_dict() for c in self.candidates]
        if self.reason:
            payload["reason"] = self.reason
        return payload


def _words_in_char_span(
    line: OCRLine, start_char: int, end_char: int
) -> list[OCRWord]:
    """Return OCRWord objects whose character span overlaps [start_char, end_char)."""
    matched: list[OCRWord] = []
    cursor = 0
    for word in line.words:
        word_start = cursor
        word_end = cursor + len(word.text)
        if word_end > start_char and word_start < end_char:
            matched.append(word)
        cursor = word_end + 1  # +1 for the single space added when joining lines
    return matched if matched else list(line.words)


def _combine_words_metrics(words: list[OCRWord]) -> tuple[float, list[int]]:
    """Compute real mean OCR confidence and union [x1, y1, x2, y2] bounding box."""
    min_x = min(w.bbox.x for w in words)
    min_y = min(w.bbox.y for w in words)
    max_x = max(w.bbox.x + w.bbox.width for w in words)
    max_y = max(w.bbox.y + w.bbox.height for w in words)
    avg_conf = round(sum(w.confidence for w in words) / len(words), 4)
    return avg_conf, [min_x, min_y, max_x, max_y]


def _make_candidate_from_span(
    line: OCRLine,
    page_number: int,
    start_char: int,
    end_char: int,
    value: str,
    label: str,
    is_labeled: bool,
) -> FieldCandidate:
    """Build a FieldCandidate using the exact OCR words for the matched span."""
    matched_words = _words_in_char_span(line, start_char, end_char)
    conf, bbox = _combine_words_metrics(matched_words)
    return FieldCandidate(
        value=value.strip(),
        confidence=conf,
        bbox=bbox,
        page=page_number,
        label=label,
        is_labeled=is_labeled,
    )


def _is_valid_name_text(text: str) -> bool:
    """Filter out placeholders or non-name strings."""
    cleaned = text.strip(" :,-.")
    if len(cleaned) < 2 or cleaned.lower() in {"n/a", "na", "none", "null", "nil"}:
        return False
    if any(ch.isdigit() for ch in cleaned):
        return False
    alpha_chars = sum(1 for ch in cleaned if ch.isalpha())
    return alpha_chars >= 2


_NON_PERSON_NAME_TOKENS = {
    "government",
    "govt",
    "authority",
    "unique",
    "identification",
    "aadhaar",
    "aadhar",
    "republic",
    "state",
    "fictional",
    "demo",
    "identity",
    "card",
    "horizon",
    "bank",
    "finance",
    "pharmacy",
    "bookstore",
    "services",
    "letter",
    "form",
    "receipt",
    "invoice",
    "male",
    "female",
    "transgender",
    "helpdesk",
    "address",
    "india",
    "ప్రభుత్వం",
    "గుర్తింపు",
    "కార్డు",
    "ఆధార్",
}


def _is_likely_person_name(text: str) -> bool:
    """Return True if an unlabeled line looks like a person's name rather than a header/label."""
    cleaned = text.strip(" :,-.")
    if not _is_valid_name_text(cleaned):
        return False
    if _ANY_FIELD_LABEL_RE.match(cleaned) or _CARE_OF_RE.match(cleaned):
        return False
    if "/" in cleaned or ":" in cleaned:
        return False
    tokens = [t.strip(".,").lower() for t in cleaned.split() if t.strip(".,")]
    if not (2 <= len(tokens) <= 5):
        return False
    if any(tok in _NON_PERSON_NAME_TOKENS for tok in tokens):
        return False
    return True


def _extract_name_candidates(
    pages: list[PageOCRResult], document_type: str = "unknown"
) -> list[FieldCandidate]:
    """Extract name candidates from labeled fields, salutations, closings, or ID-card layout."""
    labeled: list[FieldCandidate] = []
    fallback: list[FieldCandidate] = []
    id_card_fallback: list[FieldCandidate] = []

    for page in pages:
        for idx, line in enumerate(page.lines):
            match = _NAME_LABEL_RE.match(line.text)
            if match:
                val = match.group("value").strip(" ,.")
                if _is_valid_name_text(val):
                    labeled.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            match.start("value"),
                            match.end("value"),
                            val,
                            match.group("label").strip(),
                            is_labeled=True,
                        )
                    )
                continue

            dear_match = _DEAR_NAME_RE.match(line.text)
            if dear_match:
                val = dear_match.group("value").strip(" ,.")
                if (
                    val.lower() not in _GENERIC_GREETINGS
                    and _is_valid_name_text(val)
                    and len(val.split()) >= 2
                ):
                    fallback.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            dear_match.start("value"),
                            dear_match.end("value"),
                            val,
                            "salutation",
                            is_labeled=False,
                        )
                    )
                continue

            if _CLOSING_RE.match(line.text) and idx + 1 < len(page.lines):
                next_line = page.lines[idx + 1]
                val = next_line.text.strip(" ,.")
                words_lower = {w.lower() for w in val.split()}
                if (
                    _is_valid_name_text(val)
                    and 2 <= len(val.split()) <= 4
                    and not (words_lower & _NON_PERSON_SIGNATURE_WORDS)
                ):
                    fallback.append(
                        _make_candidate_from_span(
                            next_line,
                            page.page_number,
                            0,
                            len(next_line.text),
                            val,
                            "letter_signature",
                            is_labeled=False,
                        )
                    )

            # Aadhaar-style / ID-card unlabeled name above DOB/YOB or after 'To'
            if document_type == "id_card" and not id_card_fallback:
                if (
                    (_DATE_LABEL_RE.match(line.text) or _YOB_LABEL_RE.search(line.text))
                    and idx > 0
                ):
                    prev_line = page.lines[idx - 1]
                    if _is_likely_person_name(prev_line.text):
                        id_card_fallback.append(
                            _make_candidate_from_span(
                                prev_line,
                                page.page_number,
                                0,
                                len(prev_line.text),
                                prev_line.text.strip(" ,."),
                                "id_card_above_dob",
                                is_labeled=False,
                            )
                        )
                elif re.fullmatch(r"\s*to\s*[:,]?\s*", line.text, re.IGNORECASE) and idx + 1 < len(page.lines):
                    next_line = page.lines[idx + 1]
                    if _is_likely_person_name(next_line.text):
                        id_card_fallback.append(
                            _make_candidate_from_span(
                                next_line,
                                page.page_number,
                                0,
                                len(next_line.text),
                                next_line.text.strip(" ,."),
                                "id_card_after_to",
                                is_labeled=False,
                            )
                        )
                elif _CARE_OF_RE.match(line.text) and idx > 0:
                    prev_line = page.lines[idx - 1]
                    if _is_likely_person_name(prev_line.text):
                        id_card_fallback.append(
                            _make_candidate_from_span(
                                prev_line,
                                page.page_number,
                                0,
                                len(prev_line.text),
                                prev_line.text.strip(" ,."),
                                "id_card_above_care_of",
                                is_labeled=False,
                            )
                        )

    if labeled:
        return labeled
    if fallback:
        return fallback
    return id_card_fallback


def _extract_date_candidates(pages: list[PageOCRResult]) -> list[FieldCandidate]:
    """Extract date candidates from labeled date lines, YOB, or standalone date tokens."""
    labeled: list[FieldCandidate] = []
    yob_fallback: list[FieldCandidate] = []
    fallback: list[FieldCandidate] = []

    for page in pages:
        for line in page.lines:
            if _EXPIRY_DATE_LINE_RE.search(line.text):
                continue

            label_match = _DATE_LABEL_RE.match(line.text)
            if label_match:
                date_match = _DATE_VALUE_RE.search(line.text, pos=label_match.start("value"))
                if date_match:
                    labeled.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            date_match.start("date"),
                            date_match.end("date"),
                            date_match.group("date"),
                            label_match.group("label").strip(),
                            is_labeled=True,
                        )
                    )
                    continue

            yob_match = _YOB_LABEL_RE.search(line.text)
            if yob_match:
                yob_fallback.append(
                    _make_candidate_from_span(
                        line,
                        page.page_number,
                        yob_match.start("year"),
                        yob_match.end("year"),
                        yob_match.group("year"),
                        "year_of_birth",
                        is_labeled=True,
                    )
                )
                continue

            for date_match in _DATE_VALUE_RE.finditer(line.text):
                fallback.append(
                    _make_candidate_from_span(
                        line,
                        page.page_number,
                        date_match.start("date"),
                        date_match.end("date"),
                        date_match.group("date"),
                        "unlabeled_date",
                        is_labeled=False,
                    )
                )

    if labeled:
        return labeled
    if yob_fallback:
        return yob_fallback
    return fallback


def _looks_like_date(token: str) -> bool:
    """Prevent date strings like 2026-12-08 from matching as ID numbers."""
    return bool(re.fullmatch(r"\d{2,4}[-/]\d{1,2}[-/]\d{2,4}", token.strip()))


def _extract_id_candidates(
    pages: list[PageOCRResult], document_type: str
) -> list[FieldCandidate]:
    """Extract identity numbers (prefixed, Aadhaar-like 12-digit, or VID) while ignoring bill/receipt numbers."""
    labeled: list[FieldCandidate] = []
    fallback: list[FieldCandidate] = []
    vid_fallback: list[FieldCandidate] = []

    for page in pages:
        for line in page.lines:
            if _BLOCKED_ID_LINE_RE.search(line.text):
                continue

            vid_match = _VID_LABEL_RE.search(line.text)
            if vid_match:
                val = vid_match.group("value").strip(" ,.")
                vid_fallback.append(
                    _make_candidate_from_span(
                        line,
                        page.page_number,
                        vid_match.start("value"),
                        vid_match.end("value"),
                        val,
                        vid_match.group("label").strip(),
                        is_labeled=True,
                    )
                )
                continue

            match = _ID_LABEL_RE.match(line.text)
            if match:
                val = match.group("value").strip(" ,.")
                if any(ch.isdigit() for ch in val) and not _looks_like_date(val):
                    labeled.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            match.start("value"),
                            match.end("value"),
                            val,
                            match.group("label").strip(),
                            is_labeled=True,
                        )
                    )
                continue

            if document_type != "receipt":
                for aadhaar_match in _AADHAAR_LIKE_ID_RE.finditer(line.text):
                    val = aadhaar_match.group("value").strip()
                    fallback.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            aadhaar_match.start("value"),
                            aadhaar_match.end("value"),
                            val,
                            "grouped_12_digit_id",
                            is_labeled=False,
                        )
                    )
                for prefix_match in _PREFIXED_DEMO_ID_RE.finditer(line.text):
                    val = prefix_match.group("value")
                    fallback.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            prefix_match.start("value"),
                            prefix_match.end("value"),
                            val,
                            "prefixed_demo_id",
                            is_labeled=False,
                        )
                    )
                for vid16_match in _VID_16_RE.finditer(line.text):
                    val = vid16_match.group("value").strip()
                    vid_fallback.append(
                        _make_candidate_from_span(
                            line,
                            page.page_number,
                            vid16_match.start("value"),
                            vid16_match.end("value"),
                            val,
                            "grouped_16_digit_vid",
                            is_labeled=False,
                        )
                    )

    if labeled:
        return labeled
    if fallback:
        return fallback
    return vid_fallback


def _extract_address_candidates(pages: list[PageOCRResult]) -> list[FieldCandidate]:
    """Extract single-line or multi-line addresses from labeled or street-hint lines."""
    labeled: list[FieldCandidate] = []
    fallback: list[FieldCandidate] = []

    for page in pages:
        idx = 0
        while idx < len(page.lines):
            line = page.lines[idx]
            match = _ADDRESS_LABEL_RE.match(line.text)
            if match:
                parts: list[str] = []
                collected_words: list[OCRWord] = []

                first_val = match.group("value").strip(" ,")
                if first_val:
                    parts.append(first_val)
                    collected_words.extend(
                        _words_in_char_span(
                            line, match.start("value"), match.end("value")
                        )
                    )

                prev_line = line
                lookahead = idx + 1
                while lookahead < len(page.lines) and len(parts) < 5:
                    next_line = page.lines[lookahead]
                    if _ANY_FIELD_LABEL_RE.match(next_line.text):
                        break
                    if (
                        _AADHAAR_LIKE_ID_RE.search(next_line.text)
                        or _VID_16_RE.search(next_line.text)
                        or _VID_LABEL_RE.search(next_line.text)
                    ):
                        break
                    if re.search(r"\d+\.\d{2}\b", next_line.text):
                        break
                    prev_bottom = prev_line.bbox.y + prev_line.bbox.height
                    vertical_gap = next_line.bbox.y - prev_bottom
                    line_height = max(prev_line.bbox.height, 12)
                    if vertical_gap > line_height * 2.5:
                        break
                    if not next_line.text.strip():
                        break
                    parts.append(next_line.text.strip(" ,"))
                    collected_words.extend(next_line.words)
                    prev_line = next_line
                    lookahead += 1

                if parts and collected_words:
                    full_addr = ", ".join(parts)
                    conf, bbox = _combine_words_metrics(collected_words)
                    labeled.append(
                        FieldCandidate(
                            value=full_addr,
                            confidence=conf,
                            bbox=bbox,
                            page=page.page_number,
                            label=match.group("label").strip(),
                            is_labeled=True,
                        )
                    )
                idx = lookahead
                continue

            if _CARE_OF_RE.match(line.text):
                parts = [line.text.strip(" ,")]
                collected_words = list(line.words)
                prev_line = line
                lookahead = idx + 1
                while lookahead < len(page.lines) and len(parts) < 5:
                    next_line = page.lines[lookahead]
                    if _ANY_FIELD_LABEL_RE.match(next_line.text):
                        break
                    if (
                        _AADHAAR_LIKE_ID_RE.search(next_line.text)
                        or _VID_16_RE.search(next_line.text)
                        or _VID_LABEL_RE.search(next_line.text)
                    ):
                        break
                    prev_bottom = prev_line.bbox.y + prev_line.bbox.height
                    vertical_gap = next_line.bbox.y - prev_bottom
                    line_height = max(prev_line.bbox.height, 12)
                    if vertical_gap > line_height * 2.5 or not next_line.text.strip():
                        break
                    parts.append(next_line.text.strip(" ,"))
                    collected_words.extend(next_line.words)
                    prev_line = next_line
                    lookahead += 1
                if collected_words:
                    full_addr = ", ".join(parts)
                    conf, bbox = _combine_words_metrics(collected_words)
                    fallback.append(
                        FieldCandidate(
                            value=full_addr,
                            confidence=conf,
                            bbox=bbox,
                            page=page.page_number,
                            label="care_of_address",
                            is_labeled=False,
                        )
                    )
                idx = lookahead
                continue

            if (
                not _ANY_FIELD_LABEL_RE.match(line.text)
                and _STREET_HINT_RE.search(line.text)
                and any(ch.isdigit() for ch in line.text)
            ):
                conf, bbox = _combine_words_metrics(line.words)
                fallback.append(
                    FieldCandidate(
                        value=line.text.strip(" ,"),
                        confidence=conf,
                        bbox=bbox,
                        page=page.page_number,
                        label="street_pattern",
                        is_labeled=False,
                    )
                )

            idx += 1

    return labeled if labeled else fallback


def _deduplicate_candidates(
    candidates: list[FieldCandidate], normalize_id: bool = False
) -> list[FieldCandidate]:
    """Collapse repeated identical values while keeping the highest-confidence match."""
    best_by_norm: dict[str, FieldCandidate] = {}
    for cand in candidates:
        if normalize_id:
            norm = re.sub(r"[\s\-]+", "", cand.value.strip().lower())
        else:
            norm = re.sub(r"\s+", " ", cand.value.strip().lower())
        existing = best_by_norm.get(norm)
        if existing is None or cand.confidence > existing.confidence:
            best_by_norm[norm] = cand
    return list(best_by_norm.values())


def _resolve_candidates(
    candidates: list[FieldCandidate], normalize_id: bool = False
) -> ExtractedField:
    """Resolve candidate list into extracted, ambiguous, or missing ExtractedField."""
    unique = _deduplicate_candidates(candidates, normalize_id=normalize_id)
    if not unique:
        return ExtractedField(
            value=None,
            confidence=None,
            bbox=None,
            status="missing",
            reason="No matching field found in OCR output.",
        )

    if len(unique) == 1:
        winner = unique[0]
        return ExtractedField(
            value=winner.value,
            confidence=winner.confidence,
            bbox=winner.bbox,
            status="extracted",
            page=winner.page,
            matched_label=winner.label,
        )

    return ExtractedField(
        value=None,
        confidence=None,
        bbox=None,
        status="ambiguous",
        candidates=unique,
        reason=f"Multiple distinct candidates found ({len(unique)}); human review required.",
    )


def extract_fields(
    ocr_result: DocumentOCRResult | PageOCRResult,
    document_type: str = "unknown",
) -> dict[str, ExtractedField]:
    """Extract name, date, id_number, and address from Phase 2 OCR output."""
    pages = (
        [ocr_result]
        if isinstance(ocr_result, PageOCRResult)
        else list(ocr_result.pages)
    )
    if not pages:
        empty = ExtractedField(
            value=None,
            confidence=None,
            bbox=None,
            status="missing",
            reason="Document has 0 OCR pages.",
        )
        return {name: empty for name in TARGET_FIELDS}

    return {
        "name": _resolve_candidates(
            _extract_name_candidates(pages, document_type=document_type)
        ),
        "date": _resolve_candidates(_extract_date_candidates(pages)),
        "id_number": _resolve_candidates(
            _extract_id_candidates(pages, document_type=document_type),
            normalize_id=True,
        ),
        "address": _resolve_candidates(_extract_address_candidates(pages)),
    }


def find_sensitive_ocr_bboxes(
    ocr_result: DocumentOCRResult | PageOCRResult,
) -> list[dict]:
    """Find every OCR bounding box containing Aadhaar-like IDs, VIDs, or demo IDs for redaction."""
    from src.security.masking import mask_id_number

    pages = (
        [ocr_result]
        if isinstance(ocr_result, PageOCRResult)
        else list(ocr_result.pages)
    )
    patterns = (
        _VID_16_RE,
        _AADHAAR_LIKE_ID_RE,
        _PREFIXED_DEMO_ID_RE,
        re.compile(r"(?<!\d)(?P<value>\d{12,16})(?!\d)"),
    )
    regions: list[dict] = []
    seen: set[tuple[int, int, int, int, int]] = set()

    for page in pages:
        for line in page.lines:
            if _BLOCKED_ID_LINE_RE.search(line.text):
                continue
            for pat in patterns:
                for m in pat.finditer(line.text):
                    val = m.group("value").strip()
                    matched_words = _words_in_char_span(line, m.start("value"), m.end("value"))
                    _, bbox = _combine_words_metrics(matched_words)
                    key = (page.page_number, bbox[0], bbox[1], bbox[2], bbox[3])
                    if key in seen:
                        continue
                    seen.add(key)
                    regions.append(
                        {
                            "page": page.page_number,
                            "bbox": bbox,
                            "masked_value": mask_id_number(val) or "****",
                        }
                    )
            # Also redact labeled ID values (even invalid ones like 99-BAD)
            id_m = _ID_LABEL_RE.match(line.text)
            if id_m:
                val = id_m.group("value").strip(" ,.")
                matched_words = _words_in_char_span(line, id_m.start("value"), id_m.end("value"))
                _, bbox = _combine_words_metrics(matched_words)
                key = (page.page_number, bbox[0], bbox[1], bbox[2], bbox[3])
                if key not in seen:
                    seen.add(key)
                    regions.append(
                        {
                            "page": page.page_number,
                            "bbox": bbox,
                            "masked_value": mask_id_number(val) or "****",
                        }
                    )
    return regions


def extract_document_info(
    ocr_result: DocumentOCRResult | PageOCRResult,
) -> dict:
    """Run classification and field extraction, returning the standard JSON schema."""
    classification: ClassificationResult = classify_document(ocr_result)
    fields = extract_fields(
        ocr_result, document_type=classification.document_type
    )
    sensitive_bboxes = find_sensitive_ocr_bboxes(ocr_result)
    lang_fallback = bool(getattr(ocr_result, "language_fallback_used", False))
    fallback_notice = getattr(ocr_result, "fallback_notice", None)
    languages_used = getattr(ocr_result, "languages_used", "eng")
    requested_languages = getattr(ocr_result, "requested_languages", languages_used)
    return {
        "document_type": classification.document_type,
        "display_label": classification.display_label,
        "classification_confidence": classification.classification_confidence,
        "classification_reasons": classification.classification_reasons,
        "classification_is_ambiguous": classification.is_ambiguous,
        "category_scores": classification.category_scores,
        "classification_method": classification.method,
        "languages_used": languages_used,
        "requested_languages": requested_languages,
        "language_fallback_used": lang_fallback,
        "fallback_notice": fallback_notice,
        "sensitive_bboxes": sensitive_bboxes,
        "fields": {key: val.to_dict() for key, val in fields.items()},
    }
