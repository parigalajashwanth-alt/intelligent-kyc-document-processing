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
    get_available_ocr_languages,
    load_image_from_bytes,
    load_pdf_pages,
    preprocess_image,
    process_document_file,
    resolve_tesseract_cmd,
)
from src.validation import validate_and_route_document

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"
EXTENDED_DIR = PROJECT_ROOT / "datasets" / "extended"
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
    languages: str = "eng",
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
    fallback_count = 0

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
            languages=languages,
            enable_advanced_preprocessing=enable_advanced_preprocessing,
        )
        if ocr_res.language_fallback_used:
            fallback_count += 1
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
        "human_review_rate": round(manual_review_count / total_docs, 4)
        if total_docs
        else 0.0,
        "language_fallback_docs": fallback_count,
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


def run_full_benchmark(
    sample_dir: Path = SAMPLE_DIR,
    extended_dir: Path = EXTENDED_DIR,
) -> dict[str, Any]:
    """Compare baseline vs proposed system, profile CPU stages, and note external scope."""
    baseline = run_pipeline_evaluation(
        sample_dir=sample_dir, enable_advanced_preprocessing=False
    )
    proposed = run_pipeline_evaluation(
        sample_dir=sample_dir, enable_advanced_preprocessing=True
    )
    stage_profile = profile_pipeline_stages(sample_dir=sample_dir)

    available_langs = get_available_ocr_languages()
    tel_installed = "tel" in available_langs
    extended_eval: dict[str, Any] | None = None
    if (extended_dir / "ground_truth.json").is_file():
        extended_eval = run_pipeline_evaluation(
            sample_dir=extended_dir,
            enable_advanced_preprocessing=True,
            languages="eng+tel",
        )
        extended_eval["tel_pack_installed"] = tel_installed

    return {
        "baseline": baseline,
        "proposed": proposed,
        "stage_profile": stage_profile,
        "extended_telugu_suite": extended_eval,
        "external_datasets": {
            "funsd": "Pending — not bundled due to non-commercial research licence (datasets/dataset_info.md)",
            "sroie": "Pending — not bundled due to ICDAR RRC registration/licence terms (datasets/dataset_info.md)",
        },
        "available_ocr_languages": available_langs,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Format reproducible benchmark results into Markdown."""
    b = report["baseline"]
    p = report["proposed"]
    sp = report["stage_profile"]
    ext = report.get("extended_telugu_suite")
    langs = ", ".join(report.get("available_ocr_languages") or [])

    lines = [
        "# Benchmark & Evaluation Report",
        "",
        "> **Scope & Honesty Notice:** Metrics below were measured locally via `python -m datasets.benchmark` using 100% fictional synthetic KYC documents (`datasets/sample/`). External datasets (**FUNSD** and **SROIE**) are **Pending** (not downloaded/bundled due to licensing terms in `datasets/dataset_info.md`).",
        "",
        "## 1. Core Synthetic Suite Comparison (`datasets/sample/`)",
        "",
        f"- **Total Documents:** {p['total_documents']} across **{p['total_pages']} pages**",
        f"- **Installed Tesseract Languages:** `{langs}`",
        "",
        "| Metric | Baseline (No Adv. Prep.) | Proposed System | Target / Notes |",
        "| :--- | :---: | :---: | :--- |",
        f"| **Classification Accuracy** | `{b['classification_accuracy']*100:.2f}%` (`{b['classification_correct']}/{b['total_documents']}`) | `{p['classification_accuracy']*100:.2f}%` (`{p['classification_correct']}/{p['total_documents']}`) | Separate from Field F1 |",
        f"| **Field Precision (Micro)** | `{b['overall_field_metrics']['precision']:.4f}` | `{p['overall_field_metrics']['precision']:.4f}` | Across `name`, `date`, `id_number`, `address` |",
        f"| **Field Recall (Micro)** | `{b['overall_field_metrics']['recall']:.4f}` | `{p['overall_field_metrics']['recall']:.4f}` | Target F1 >= `0.85` |",
        f"| **Field F1 Score (Micro)** | `{b['overall_field_metrics']['f1']:.4f}` | **`{p['overall_field_metrics']['f1']:.4f}`** | Synthetic suite |",
        f"| **STP Rate (Complete Docs)** | `{b['stp_rate_valid_complete_docs']*100:.2f}%` | **`{p['stp_rate_valid_complete_docs']*100:.2f}%`** | Valid complete docs auto-approved |",
        f"| **Human Review Rate (All Docs)** | `{b['human_review_rate']*100:.2f}%` | `{p['human_review_rate']*100:.2f}%` | Includes intentional incomplete/invalid docs |",
        f"| **Avg CPU Time / Page** | `{b['cpu_performance']['avg_time_per_page_sec']:.4f} s` | **`{p['cpu_performance']['avg_time_per_page_sec']:.4f} s`** | Target `< 3.0 s` (`{p['cpu_performance']['max_time_per_page_sec']:.4f} s` max) |",
        f"| **CPU Throughput** | `{b['cpu_performance']['pages_per_minute']:.2f} ppm` | **`{p['cpu_performance']['pages_per_minute']:.2f} ppm`** | Pages processed per minute |",
        "",
        "### Per-Field Breakdown (Proposed System)",
        "",
        "| Field | TP | FP | FN | Precision | Recall | F1 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for fname in FIELDS:
        fm = p["per_field_metrics"][fname]
        lines.append(
            f"| `{fname}` | {fm['tp']} | {fm['fp']} | {fm['fn']} | `{fm['precision']:.4f}` | `{fm['recall']:.4f}` | `{fm['f1']:.4f}` |"
        )

    lines.extend([
        "",
        "## 2. CPU Stage Profiling",
        "",
        "| Stage | Avg Time / Page (s) |",
        "| :--- | :---: |",
        f"| Image Decode / PDF Rasterization | `{sp['avg_load_decode_sec']:.4f} s` |",
        f"| OpenCV Preprocessing | `{sp['avg_opencv_preprocess_sec']:.4f} s` |",
        f"| Tesseract OCR | `{sp['avg_tesseract_ocr_sec']:.4f} s` |",
        f"| Classification + Extraction + Validation | `{sp['avg_extract_validate_sec']:.4f} s` |",
        "",
        "## 3. Separate Telugu / Bilingual Synthetic Check (`datasets/extended/`)",
        "",
    ])
    if ext:
        tel_status = "Installed (`tel`)" if ext.get("tel_pack_installed") else "Not installed locally (`eng` fallback triggered -> routed safely to `manual_review`)"
        lines.extend([
            f"- **Telugu Language Pack Status:** {tel_status}",
            f"- **Documents Evaluated:** {ext['total_documents']} | **Fallback Triggered:** {ext['language_fallback_docs']} | **Human Review Rate:** `{ext['human_review_rate']*100:.2f}%`",
            f"- **Field F1 (with current local tessdata):** `{ext['overall_field_metrics']['f1']:.4f}`",
        ])
    else:
        lines.append("- Not generated yet.")

    lines.extend([
        "",
        "## 4. External Datasets",
        "",
        f"- **FUNSD:** {report['external_datasets']['funsd']}",
        f"- **SROIE:** {report['external_datasets']['sroie']}",
    ])
    return "\n".join(lines) + "\n"


def save_benchmark_reports(report: dict[str, Any]) -> tuple[Path, Path]:
    """Write reproducible JSON and Markdown benchmark reports under docs/."""
    docs_dir = PROJECT_ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    json_path = docs_dir / "benchmark_report.json"
    md_path = docs_dir / "test_report.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path


if __name__ == "__main__":
    report = run_full_benchmark()
    save_benchmark_reports(report)
    print(json.dumps(report, indent=2))
