# Phase 8 Benchmark & Test Report

> **Scope & Honesty Notice:** All metrics below were measured locally on an **Apple M2 (macOS)** CPU using our **16-document (17-page) 100% fictional synthetic KYC dataset** (`datasets/benchmark.py`). External public benchmarks (**FUNSD** and **SROIE**) are **Pending** (not downloaded/bundled in this repository due to dataset licensing terms in `datasets/dataset_info.md`).

---

## 1. Benchmark Dataset Summary (`datasets/sample/`)

- **Total documents:** 16 (`5` forms, `4` receipts, `4` ID-style cards, `3` letters) across **17 pages**
- **File formats:** `PNG` (11), `JPEG` (3), `PDF` (2, including 1 two-page PDF)
- **Variations included:** Clean layouts, label variations (`Applicant Name`, `DOB`, `Identity No`, `Residential Address`), tilted scans (`+3.5°`, `-3.0°`), low contrast, Gaussian blur, signature-line fallback, missing mandatory fields, and malformed demo IDs (`99-BAD`).

---

## 2. Baseline vs. Proposed System Comparison

- **Baseline:** Raw grayscale OCR without OpenCV deskewing, CLAHE contrast normalization, or unsharp enhancement (`enable_advanced_preprocessing=False`).
- **Proposed System:** Full OpenCV preprocessing (blur check, deskewing, adaptive scaling, CLAHE/sharpening) + Tesseract OCR 5.5.5 + rule-based classification, extraction, and validation (`enable_advanced_preprocessing=True`).

| Metric | Baseline (No Adv. Prep.) | Proposed System | Target / Notes |
| :--- | :---: | :---: | :--- |
| **Classification Accuracy** | `100.0%` (`16/16`) | `100.0%` (`16/16`) | Measured separately from field F1 |
| **Field-Level Precision (Micro)** | `0.9815` (`53 / 54`) | `0.9815` (`53 / 54`) | Across `name`, `date`, `id_number`, `address` |
| **Field-Level Recall (Micro)** | `0.9636` (`53 / 55`) | `0.9636` (`53 / 55`) | Target F1 ≥ `0.85` met on synthetic suite |
| **Field-Level F1 Score (Micro)** | `0.9725` | `0.9725` | Synthetic suite only |
| **STP Rate (Valid Complete Docs)** | `83.33%` (`10/12`) | **`91.67%` (`11/12`)** | Proposed recovers tilted+blurry ID card |
| **STP Rate (All 16 Docs)** | `62.50%` (`10/16`) | **`68.75%` (`11/16`)** | 4 docs intentionally incomplete/invalid |
| **Avg. CPU Time / Page** | `0.1575 s` | `0.1665 s` | Target `< 3.0 s` met (`0.2036 s` max) |
| **CPU Throughput** | `311.82 pages/min` | `304.66 pages/min` | Measured across 17 pages on Apple M2 |

### Per-Field Breakdown (Proposed System)
| Field | TP | FP | FN | Precision | Recall | F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `name` | 14 | 1 | 1 | `0.9333` | `0.9333` | `0.9333` |
| `date` | 14 | 0 | 1 | `1.0000` | `0.9333` | `0.9655` |
| `id_number` | 11 | 0 | 0 | `1.0000` | `1.0000` | `1.0000` |
| `address` | 14 | 0 | 0 | `1.0000` | `1.0000` | `1.0000` |

---

## 3. CPU Stage Profiling (17 Pages on Apple M2)

| Pipeline Stage | Avg. Time / Page (sec) | Share of CPU Time |
| :--- | :---: | :---: |
| Image Decode / PDF Rasterization (`pypdfium2` @ 200 DPI) | `0.0044 s` | `2.6%` |
| OpenCV Preprocessing (deskew, resize, CLAHE/sharpen, blur) | `0.0134 s` | `7.9%` |
| **Tesseract OCR (`pytesseract.image_to_data`)** | **`0.1514 s`** | **`89.3%` (Bottleneck)** |
| Rule Classification + Extraction + Validation | `0.0004 s` | `0.2%` |

**Optimization Findings:**
- Tesseract LSTM inference accounts for ~89% of CPU latency; OpenCV preprocessing adds only ~13 ms/page while raising STP on degraded scans.
- Oversized scans are capped at `max_width=2400` px and PDFs render at `200 DPI`, keeping worst-case single-page latency at `0.2036 s` (well below the `3.0 s` target).

---

## 4. Measured Error Cases & Known Limitations

1. **OCR Character Confusion (`id_card_invalid_id.png`):** Tesseract read `"Deepa Iyer"` as `"Deepa lyer"` (`I` → `l`), causing 1 FP + 1 FN on `name`. Human review catches this cleanly.
2. **Multi-Date Ambiguity (`id_card_compact.jpg`):** Document contains both `DOB: 09/07/1996` and `Issued On: 01/01/2024`; the extractor flagged `date` as `ambiguous` (`manual_review`) rather than guessing.
3. **Synthetic Scope:** Synthetic samples use printed typography; real-world mobile camera photos (glare, shadows, handwriting, complex multi-column FUNSD/SROIE layouts) are **not yet measured** (`FUNSD`: Pending, `SROIE`: Pending).

---

## 5. Reproducing This Benchmark

```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
python -m datasets.generate_synthetic_data
python -m datasets.benchmark
```
