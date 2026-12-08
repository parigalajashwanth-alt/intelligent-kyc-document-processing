"""Explainable rule-based document classifier for KYC OCR output."""

from dataclasses import dataclass, field
import re
from typing import Iterable

from src.ocr_engine.ocr import DocumentOCRResult, PageOCRResult

DOCUMENT_CATEGORIES = ("form", "receipt", "id_card", "letter")

CATEGORY_DISPLAY_NAMES = {
    "form": "Form",
    "receipt": "Receipt",
    "id_card": "ID-style card",
    "letter": "Letter",
    "unknown": "Unknown",
}


@dataclass(frozen=True)
class ClassificationResult:
    """Structured output from the rule-based document classifier."""

    document_type: str
    display_label: str
    classification_confidence: float
    classification_reasons: list[str]
    is_ambiguous: bool
    category_scores: dict[str, float] = field(default_factory=dict)
    method: str = "rule_based"

    def to_dict(self) -> dict:
        return {
            "document_type": self.document_type,
            "display_label": self.display_label,
            "classification_confidence": self.classification_confidence,
            "classification_reasons": self.classification_reasons,
            "is_ambiguous": self.is_ambiguous,
            "category_scores": self.category_scores,
            "method": self.method,
        }


# Each rule is (regex_pattern, weight, human_readable_reason).
_CATEGORY_RULES: dict[str, list[tuple[str, float, str]]] = {
    "receipt": [
        (r"\breceipt\b", 3.0, "keyword: receipt"),
        (r"\binvoice\b", 2.5, "keyword: invoice"),
        (r"\bsubtotal\b", 2.5, "keyword: subtotal"),
        (r"\bgrand\s+total\b", 2.5, "keyword: grand total"),
        (r"\btotal\s+(?:amount|due|paid)\b", 2.5, "keyword: total amount"),
        (r"\b(?:tax|gst|vat)\b", 1.8, "keyword: tax/gst/vat"),
        (r"\b(?:qty|quantity)\b", 2.0, "keyword: quantity"),
        (r"\b(?:payment\s+method|cashier|bill\s+no\.?|receipt\s+no\.?)\b", 2.2, "keyword: billing/payment label"),
        (r"\bthank\s+you\s+for\s+(?:shopping|your\s+purchase)\b", 2.0, "phrase: shopping thank-you"),
        (r"\btotal\b", 1.0, "keyword: total"),
        (r"\b(?:paid|discount|change\s+due)\b", 1.0, "keyword: payment term"),
        (r"(?:రసీదు|బిల్లు|మొత్తం|పన్ను|చెల్లింపు)", 2.6, "telugu: receipt keyword"),
    ],
    "form": [
        (r"\b(?:kyc\s+application|application\s+form|kyc\s+form)\b", 3.5, "phrase: application/kyc form"),
        (r"\bregistration\s+form\b", 3.0, "phrase: registration form"),
        (r"\bapplication\s+(?:no|num|number)\b", 2.5, "keyword: application number"),
        (r"\b(?:applicant\s+name|account\s+type|occupation|marital\s+status)\b", 2.0, "keyword: form field label"),
        (r"\bsignature\b", 2.0, "keyword: signature"),
        (r"\bdeclaration\b", 2.0, "keyword: declaration"),
        (r"\bdate\s+of\s+birth\b", 1.2, "keyword: date of birth"),
        (r"\bfull\s+name\b", 1.0, "keyword: full name"),
        (r"\bplease\s+(?:fill|complete|tick)\b", 1.5, "phrase: form instruction"),
        (r"(?:దరఖాస్తు|ఫారం|సంతకం|ధృవీకరణ)", 2.6, "telugu: form keyword"),
    ],
    "id_card": [
        (r"\b(?:identity\s+card|id\s+card|identification\s+card)\b", 3.8, "phrase: identity/id card"),
        (r"\b(?:aadhaar|aadhar|adhaar|uidai|unique\s+identification)\b", 3.6, "keyword: aadhaar-style id"),
        (r"\b(?:vid|virtual\s+id|enrol(?:l)?ment\s*(?:no|num|number)?)\b", 2.4, "keyword: virtual/enrolment id"),
        (r"\b(?:demo\s+id|card\s+no\.?|card\s+number)\b", 2.6, "keyword: card identifier"),
        (r"\b(?:valid\s+thru|valid\s+until|expiry\s+date)\b", 2.4, "keyword: card validity date"),
        (r"\b(?:issue\s+date|issued\s+on|download\s+date)\b", 1.8, "keyword: issue/download date"),
        (r"\b(?:cardholder|holder\s+name)\b", 2.2, "keyword: cardholder"),
        (r"\b(?:id\s+number|id\s+no\.?|identity\s+no\.?)\b", 1.8, "keyword: id number"),
        (r"\b(?:dob|date\s+of\s+birth|year\s+of\s+birth|yob)\b", 1.6, "keyword: dob/yob"),
        (r"\b(?:blood\s+group|nationality|gender|sex|male|female|transgender)\b", 1.8, "keyword: personal/gender attribute"),
        (r"\b(?:government\s+of|govt\.?\s+of|helpdesk|mera\s+aadhaar|meri\s+pehchaan)\b", 1.8, "keyword: authority-style id cue"),
        (r"(?:గుర్తింపు\s+కార్డు|కార్డు\s+సంఖ్య|పుట్టిన\s+తేదీ|పుట్టిన\s+సంవత్సరం|ఆధార్|విఐడి|పురుషుడు|స్త్రీ|భారత\s+ప్రభుత్వం)", 3.0, "telugu: id card keyword"),
    ],
    "letter": [
        (r"\bto\s+whom\s+it\s+may\s+concern\b", 3.2, "phrase: to whom it may concern"),
        (r"\bdear\s+[a-z]+\b", 2.8, "salutation: dear ..."),
        (r"\b(?:yours\s+sincerely|yours\s+faithfully|sincerely)\b", 2.8, "closing: sincerely/faithfully"),
        (r"\b(?:best\s+regards|warm\s+regards|kind\s+regards|regards)\b", 2.2, "closing: regards"),
        (r"^\s*(?:subject|re)\s*:", 2.5, "header: subject/re"),
        (r"\b(?:hereby|enclosed|please\s+find\s+attached)\b", 1.8, "phrase: formal letter wording"),
        (r"(?:లేఖ|విషయం|గౌరవనీయులైన|ధన్యవాదములు)", 2.6, "telugu: letter keyword"),
    ],
}


def _count_label_value_lines(lines: Iterable[str]) -> int:
    """Count lines that resemble 'Field Label: value' entries."""
    pattern = re.compile(r"^[A-Za-z][A-Za-z0-9 /\-\.]{1,28}:\s+\S+")
    return sum(1 for line in lines if pattern.match(line.strip()))


def _count_price_lines(lines: Iterable[str]) -> int:
    """Count lines containing formatted currency or decimal line-item prices."""
    pattern = re.compile(r"(?:[$₹€£]|INR|Rs\.?|USD)?\s*\d{1,6}\.\d{2}\b")
    return sum(1 for line in lines if pattern.search(line))


def _count_prose_lines(lines: Iterable[str]) -> int:
    """Count narrative sentence-like lines typical of letters."""
    return sum(1 for line in lines if len(line.split()) >= 10)


def _has_grouped_id_pattern(text: str) -> bool:
    """Detect 12-digit Aadhaar-like or 16-digit VID grouped numeric ID patterns."""
    return bool(
        re.search(r"(?<!\d)\d{4}[\s\-]+\d{4}[\s\-]+\d{4}(?:[\s\-]+\d{4})?(?!\d)", text)
    )


def classify_text(
    text: str,
    min_score_threshold: float = 2.0,
    ambiguity_margin: float = 0.8,
) -> ClassificationResult:
    """Classify OCR text into form, receipt, id_card, letter, or unknown.

    This uses transparent keyword weights and simple layout cues (no trained ML).
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ClassificationResult(
            document_type="unknown",
            display_label=CATEGORY_DISPLAY_NAMES["unknown"],
            classification_confidence=0.0,
            classification_reasons=["no OCR text available"],
            is_ambiguous=True,
            category_scores={cat: 0.0 for cat in DOCUMENT_CATEGORIES},
        )

    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    scores: dict[str, float] = {cat: 0.0 for cat in DOCUMENT_CATEGORIES}
    reasons: dict[str, list[str]] = {cat: [] for cat in DOCUMENT_CATEGORIES}

    for category, rules in _CATEGORY_RULES.items():
        for pattern, weight, reason in rules:
            if re.search(pattern, cleaned, flags=re.IGNORECASE | re.MULTILINE):
                scores[category] += weight
                reasons[category].append(reason)

    # Structural cues complement keyword matches.
    price_lines = _count_price_lines(lines)
    if price_lines >= 2:
        scores["receipt"] += 2.0
        reasons["receipt"].append(f"layout: {price_lines} decimal price lines")

    label_lines = _count_label_value_lines(lines)
    if label_lines >= 3:
        scores["form"] += 1.8
        reasons["form"].append(f"layout: {label_lines} label-value lines")

    word_count = len(cleaned.split())
    if len(lines) <= 10 and word_count <= 75 and scores["id_card"] >= 1.8:
        scores["id_card"] += 1.2
        reasons["id_card"].append("layout: compact card-length text")

    if price_lines < 2 and _has_grouped_id_pattern(cleaned):
        scores["id_card"] += 2.6
        reasons["id_card"].append("layout: 12/16-digit grouped ID number")

    prose_lines = _count_prose_lines(lines)
    if prose_lines >= 2:
        scores["letter"] += 1.8
        reasons["letter"].append(f"layout: {prose_lines} paragraph lines")

    rounded_scores = {cat: round(val, 2) for cat, val in scores.items()}
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_cat, best_score = ranked[0]
    second_cat, second_score = ranked[1]
    total_score = sum(scores.values())

    if best_score < min_score_threshold or total_score <= 0:
        weak_reasons = [
            f"weak signal ({cat}: {score:.1f})"
            for cat, score in ranked
            if score > 0
        ]
        if not weak_reasons:
            weak_reasons = ["no matching category keywords or layout signals"]
        low_conf = round(min(0.45, best_score / 5.0), 4)
        return ClassificationResult(
            document_type="unknown",
            display_label=CATEGORY_DISPLAY_NAMES["unknown"],
            classification_confidence=low_conf,
            classification_reasons=weak_reasons,
            is_ambiguous=True,
            category_scores=rounded_scores,
        )

    is_ambiguous = second_score >= min_score_threshold and (
        (best_score - second_score) <= ambiguity_margin
        or (second_score / best_score) >= 0.65
    )
    dominance = best_score / total_score
    strength = min(1.0, best_score / 7.5)
    confidence = 0.55 * dominance + 0.45 * strength
    if is_ambiguous:
        confidence = min(confidence, 0.65)
        matched_reasons = reasons[best_cat] + [
            f"ambiguous: close score with {second_cat} ({second_score:.1f} vs {best_score:.1f})"
        ]
    else:
        matched_reasons = reasons[best_cat]

    confidence = round(max(0.0, min(0.99, confidence)), 4)

    return ClassificationResult(
        document_type=best_cat,
        display_label=CATEGORY_DISPLAY_NAMES[best_cat],
        classification_confidence=confidence,
        classification_reasons=matched_reasons,
        is_ambiguous=is_ambiguous,
        category_scores=rounded_scores,
    )


def classify_document(
    ocr_result: DocumentOCRResult | PageOCRResult,
    min_score_threshold: float = 2.0,
    ambiguity_margin: float = 0.8,
) -> ClassificationResult:
    """Classify a Phase 2 OCR result object into a KYC document category."""
    return classify_text(
        ocr_result.full_text,
        min_score_threshold=min_score_threshold,
        ambiguity_margin=ambiguity_margin,
    )
