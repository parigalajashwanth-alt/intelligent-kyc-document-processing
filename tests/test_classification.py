"""Phase 3 tests for explainable rule-based document classification."""

from pathlib import Path

from src.config import PROJECT_ROOT
from src.extraction import classify_document, classify_text
from src.ocr_engine import process_document_file

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def test_classify_synthetic_form_via_ocr() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_form.png")
    cls_res = classify_document(ocr_res)

    assert cls_res.document_type == "form"
    assert cls_res.display_label == "Form"
    assert cls_res.classification_confidence > 0.6
    assert cls_res.is_ambiguous is False
    assert cls_res.method == "rule_based"
    assert len(cls_res.classification_reasons) >= 1


def test_classify_synthetic_receipt_via_ocr() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_receipt.png")
    cls_res = classify_document(ocr_res)

    assert cls_res.document_type == "receipt"
    assert cls_res.display_label == "Receipt"
    assert cls_res.classification_confidence > 0.6
    assert cls_res.is_ambiguous is False


def test_classify_synthetic_id_card_via_ocr() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_id_card.png")
    cls_res = classify_document(ocr_res)

    assert cls_res.document_type == "id_card"
    assert cls_res.display_label == "ID-style card"
    assert cls_res.classification_confidence > 0.6
    assert cls_res.is_ambiguous is False


def test_classify_synthetic_letter_via_ocr() -> None:
    ocr_res = process_document_file(SAMPLE_DIR / "sample_letter.png")
    cls_res = classify_document(ocr_res)

    assert cls_res.document_type == "letter"
    assert cls_res.display_label == "Letter"
    assert cls_res.classification_confidence > 0.6
    assert cls_res.is_ambiguous is False


def test_classify_empty_and_unrecognized_documents() -> None:
    empty_res = classify_text("")
    assert empty_res.document_type == "unknown"
    assert empty_res.classification_confidence == 0.0
    assert empty_res.is_ambiguous is True

    random_res = classify_text(
        "Blue sky over quiet hills.\nTrees and rivers in morning light."
    )
    assert random_res.document_type == "unknown"
    assert random_res.classification_confidence < 0.5
    assert random_res.is_ambiguous is True
    assert len(random_res.classification_reasons) >= 1


def test_classify_ambiguous_mixed_document() -> None:
    mixed_text = (
        "Invoice Receipt\n"
        "Subtotal: 100.00\n"
        "Grand Total: 118.00\n"
        "Application Form\n"
        "Signature: Demo User\n"
        "Declaration: Confirmed\n"
    )
    res = classify_text(mixed_text)
    assert res.document_type in {"receipt", "form"}
    assert res.is_ambiguous is True
    assert res.classification_confidence <= 0.65
    assert any("ambiguous" in reason for reason in res.classification_reasons)
