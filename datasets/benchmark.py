"""Reproducible CPU benchmarking and baseline comparison for synthetic KYC docs."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import time
from typing import Any

import pytesseract

from src.config import PROJECT_ROOT
from src.extraction import extract_document_info
from src.ocr_engine import (
    load_image_from_bytes,
    load_pdf_pages,
    preprocess_image,
    process_document_file,
    resolve_tesseract_cmd,
)
from src.validation import validate_and_route_document

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"
FIELDS = ("name", "date", "id_number", "address")


@dataclass
class FieldCounts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def precision(self) -> float:
        denom = self.tp + self.fp
        return round(self.tp / denom, 4) if denom > 0 else 0.0

    def recall(self) -> float:
        denom = self.tp + self.fn
        return round(self.tp / denom, 4) if denom > 0 else 0.0

    def f1(self) -> float:
        p = self.precision()
        r = self.recall()
        return round((2 * p * r) / (p + r), 4) if (p + r) > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": self.precision(),
            "recall": self.recall(),
            "f1": self.f1(),
        }


def _normalize_text(val: str | None) -> str | None:
    if val is None:
        return None
    cleaned = re.sub(r"\s+", " ", val.strip().lower())
    cleaned = re.sub(r"\s*,\s*", ", ", cleaned)
    return cleaned or None


def run_pipeline_evaluation(
    sample_dir: Path = SAMPLE_DIR,
    enable_advanced_preprocessing: bool = True,
) -> dict[str, Any]:
    """Evaluate classification accuracy, field F1, STP rate, and CPU speed."""
    gt_path = sample_dir / "ground_truth.json"
    ground_truth: dict[str, dict] = json.loads(gt_path.read_text(encoding="utf-8"))

    total_docs = len(ground_truth)
    total_pages = 0
    correct_classifications = 0
    auto_approved_count = 0
    manual_review_count = 0
    rejected_count = 0
    complete_docs_count = 0
    complete_docs_auto_approved = 0

    per_field = {f: FieldCounts() for f in FIELDS}
    overall = FieldCounts()
    page_times: list[float] = []
    doc_times: list[float] = []
    per_document_results: list[dict[str, Any]] = []

    for filename, truth in ground_truth.items():
        file_path = sample_dir / filename
        start = time.perf_counter()
        ocr_res = process_document_file(
            file_path,
            enable_advanced_preprocessing=enable_advanced_preprocessing,
        )
        extracted = extract_document_info(ocr_res)
        validated = validate_and_route_document(extracted)
        doc_elapsed = round(time.perf_counter() - start, 4)

        doc_times.append(doc_elapsed)
        total_pages += ocr_res.page_count
        for page in ocr_res.pages:
            page_times.append(page.processing_time_sec)

        pred_type = extracted["document_type"]
        if pred_type == truth["document_type"]:
            correct_classifications += 1

        status = validated["document_status"]
        if status == "auto_approved":
            auto_approved_count += 1
        elif status == "manual_review":
            manual_review_count += 1
        else:
            rejected_count += 1

        if truth.get("expected_status") == "auto_approved":
            complete_docs_count += 1
            if status == "auto_approved":
                complete_docs_auto_approved += 1

        mismatches: list[str] = []
        for field_name in FIELDS:
            gt_val = _normalize_text(truth["fields"].get(field_name))
            pred_raw = extracted["fields"][field_name].get("value")
            pred_val = _normalize_text(pred_raw)

            if gt_val is not None and pred_val == gt_val:
                per_field[field_name].tp += 1
                overall.tp += 1
            elif gt_val is None and pred_val is None:
                continue
            elif gt_val is None and pred_val is not None:
                per_field[field_name].fp += 1
                overall.fp += 1
                mismatches.append(f"{field_name}: false positive ({pred_raw})")
            elif gt_val is not None and pred_val is None:
                per_field[field_name].fn += 1
                overall.fn += 1
                mismatches.append(f"{field_name}: missed")
            else:
                # Wrong extracted value counts as both FP and FN.
                per_field[field_name].fp += 1
                per_field[field_name].fn += 1
                overall.fp += 1
                overall.fn += 1
                mismatches.append(f"{field_name}: mismatch (got '{pred_raw}')")

        per_document_results.append(
            {
                "filename": filename,
                "quality_tag": truth.get("quality_tag", "clean"),
                "expected_type": truth["document_type"],
                "predicted_type": pred_type,
                "expected_status": truth.get("expected_status"),
                "actual_status": status,
                "doc_time_sec": doc_elapsed,
                "pages": ocr_res.page_count,
                "avg_ocr_confidence": ocr_res.average_confidence,
                "mismatches": mismatches,
            }
        )

    total_time = round(sum(doc_times), 4)
    avg_time_per_page = round(sum(page_times) / len(page_times), 4) if page_times else 0.0
    max_time_per_page = round(max(page_times), 4) if page_times else 0.0
    pages_per_min = (
        round((total_pages / total_time) * 60.0, 2) if total_time > 0 else 0.0
    )

    return {
        "mode": "proposed" if enable_advanced_preprocessing else "baseline_no_advanced_prep",
        "total_documents": total_docs,
        "total_pages": total_pages,
        "classification_accuracy": round(correct_classifications / total_docs, 4)
        if total_docs
        else 0.0,
        "classification_correct": correct_classifications,
        "overall_field_metrics": overall.to_dict(),
        "per_field_metrics": {f: per_field[f].to_dict() for f in FIELDS},
        "stp_rate_all_docs": round(auto_approved_count / total_docs, 4)
        if total_docs
        else 0.0,
        "stp_rate_valid_complete_docs": round(
            complete_docs_auto_approved / complete_docs_count, 4
        )
        if complete_docs_count
        else 0.0,
        "status_counts": {
            "auto_approved": auto_approved_count,
            "manual_review": manual_review_count,
            "rejected": rejected_count,
        },
        "cpu_performance": {
            "total_pipeline_time_sec": total_time,
            "avg_time_per_page_sec": avg_time_per_page,
            "max_time_per_page_sec": max_time_per_page,
            "pages_per_minute": pages_per_min,
            "meets_under_3s_per_page": avg_time_per_page < 3.0 and max_time_per_page < 3.0,
        },
        "documents": per_document_results,
    }


def profile_pipeline_stages(sample_dir: Path = SAMPLE_DIR) -> dict[str, float]:
    """Measure average CPU time spent in each pipeline stage across all samples."""
    resolve_tesseract_cmd()
    gt_path = sample_dir / "ground_truth.json"
    ground_truth: dict[str, dict] = json.loads(gt_path.read_text(encoding="utf-8"))

    load_total = 0.0
    prep_total = 0.0
    ocr_total = 0.0
    logic_total = 0.0
    page_count = 0

    for filename in ground_truth:
        file_path = sample_dir / filename
        raw_bytes = file_path.read_bytes()

        t0 = time.perf_counter()
        if file_path.suffix.lower() == ".pdf":
            pages_bgr = load_pdf_pages(raw_bytes)
        else:
            pages_bgr = [load_image_from_bytes(raw_bytes, filename=filename)]
        load_total += time.perf_counter() - t0

        for bgr in pages_bgr:
            page_count += 1
            t1 = time.perf_counter()
            prep = preprocess_image(bgr, enable_advanced=True)
            prep_total += time.perf_counter() - t1

            t2 = time.perf_counter()
            pytesseract.image_to_data(
                prep.ocr_image,
                lang="eng",
                config="--oem 3 --psm 6",
                output_type=pytesseract.Output.DICT,
            )
            ocr_total += time.perf_counter() - t2

        # Run full pipeline once to time extraction + validation cleanly.
        ocr_res = process_document_file(file_path, enable_advanced_preprocessing=True)
        t3 = time.perf_counter()
        extracted = extract_document_info(ocr_res)
        validate_and_route_document(extracted)
        logic_total += time.perf_counter() - t3

    denom = max(1, page_count)
    return {
        "pages_profiled": page_count,
        "avg_load_decode_sec": round(load_total / denom, 4),
        "avg_opencv_preprocess_sec": round(prep_total / denom, 4),
        "avg_tesseract_ocr_sec": round(ocr_total / denom, 4),
        "avg_extract_validate_sec": round(logic_total / denom, 4),
    }


def run_full_benchmark(sample_dir: Path = SAMPLE_DIR) -> dict[str, Any]:
    """Compare baseline vs proposed system and profile CPU pipeline stages."""
    baseline = run_pipeline_evaluation(
        sample_dir=sample_dir, enable_advanced_preprocessing=False
    )
    proposed = run_pipeline_evaluation(
        sample_dir=sample_dir, enable_advanced_preprocessing=True
    )
    stage_profile = profile_pipeline_stages(sample_dir=sample_dir)
    return {
        "baseline": baseline,
        "proposed": proposed,
        "stage_profile": stage_profile,
    }


if __name__ == "__main__":
    report = run_full_benchmark()
    print(json.dumps(report, indent=2))
