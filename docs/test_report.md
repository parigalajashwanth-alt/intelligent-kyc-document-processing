# Benchmark & Evaluation Report

> **Scope & Honesty Notice:** Metrics below were measured locally via `python -m datasets.benchmark` using 100% fictional synthetic KYC documents (`datasets/sample/`). External datasets (**FUNSD** and **SROIE**) are **Pending** (not downloaded/bundled due to licensing terms in `datasets/dataset_info.md`).

## 1. Core Synthetic Suite Comparison (`datasets/sample/`)

- **Total Documents:** 16 across **17 pages**
- **Installed Tesseract Languages:** `eng, osd`

| Metric | Baseline (No Adv. Prep.) | Proposed System | Target / Notes |
| :--- | :---: | :---: | :--- |
| **Classification Accuracy** | `100.00%` (`16/16`) | `100.00%` (`16/16`) | Separate from Field F1 |
| **Field Precision (Micro)** | `0.9815` | `0.9815` | Across `name`, `date`, `id_number`, `address` |
| **Field Recall (Micro)** | `0.9636` | `0.9636` | Target F1 >= `0.85` |
| **Field F1 Score (Micro)** | `0.9725` | **`0.9725`** | Synthetic suite |
| **STP Rate (Complete Docs)** | `83.33%` | **`91.67%`** | Valid complete docs auto-approved |
| **Human Review Rate (All Docs)** | `37.50%` | `31.25%` | Includes intentional incomplete/invalid docs |
| **Avg CPU Time / Page** | `0.1601 s` | **`0.1676 s`** | Target `< 3.0 s` (`0.2077 s` max) |
| **CPU Throughput** | `308.56 ppm` | **`301.28 ppm`** | Pages processed per minute |

### Per-Field Breakdown (Proposed System)

| Field | TP | FP | FN | Precision | Recall | F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `name` | 14 | 1 | 1 | `0.9333` | `0.9333` | `0.9333` |
| `date` | 14 | 0 | 1 | `1.0000` | `0.9333` | `0.9655` |
| `id_number` | 11 | 0 | 0 | `1.0000` | `1.0000` | `1.0000` |
| `address` | 14 | 0 | 0 | `1.0000` | `1.0000` | `1.0000` |

## 2. CPU Stage Profiling

| Stage | Avg Time / Page (s) |
| :--- | :---: |
| Image Decode / PDF Rasterization | `0.0045 s` |
| OpenCV Preprocessing | `0.0136 s` |
| Tesseract OCR | `0.1537 s` |
| Classification + Extraction + Validation | `0.0005 s` |

## 3. Separate Telugu / Bilingual Synthetic Check (`datasets/extended/`)

- **Telugu Language Pack Status:** Not installed locally (`eng` fallback triggered -> routed safely to `manual_review`)
- **Documents Evaluated:** 2 | **Fallback Triggered:** 2 | **Human Review Rate:** `100.00%`
- **Field F1 (with current local tessdata):** `0.6154`

## 4. External Datasets

- **FUNSD:** Pending — not bundled due to non-commercial research licence (datasets/dataset_info.md)
- **SROIE:** Pending — not bundled due to ICDAR RRC registration/licence terms (datasets/dataset_info.md)

## 5. Production Environment & Benchmark Limitations

- **Local vs. Cloud Free-Tier CPU:** Local benchmark timings (`0.1676 s/page`) were measured on Apple Silicon M2 CPU. On Render Free tier (`512 MB` RAM, shared vCPU with `OMP_THREAD_LIMIT=1`), observed end-to-end document processing latency is ~`2.7–3.2 s/doc`, and idle containers incur ~`30–50 s` cold starts.
- **Container Telugu OCR:** While local macOS (`eng, osd`) triggers `eng` fallback on Telugu documents, the deployed Docker image includes `tesseract-ocr-tel` and verified `eng+tel` extraction on `telugu_bilingual_form.png` (`auto_approved`).
- **Ephemeral Demo Storage:** Render Free tier uses `/tmp/kyc_records.db` (resets on container restart/redeploy) and single-worker in-memory rate limiting.
