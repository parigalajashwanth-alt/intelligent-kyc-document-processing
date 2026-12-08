# Intelligent KYC Document Processing (BFSI)

An automated, beginner-friendly **Know Your Customer (KYC)** document processing demo built for Banking, Financial Services, and Insurance (BFSI).

> **Important Disclaimer**
> This is a **hackathon / educational demonstration system** using synthetic documents only. It does **not** perform official government identity verification or real banking KYC compliance checks.

---

## What This Project Does

1. **Upload Documents:** Accepts `JPG`, `JPEG`, `PNG`, and `PDF` files with file-type and file-size validation.
2. **Preprocess & OCR:** Cleans scanned/photographed images with OpenCV (grayscale, thresholding, optional deskew & blur checks) and extracts text, bounding boxes, and real word-level confidence scores via Tesseract OCR.
3. **Classify Documents:** Categorizes each document into `Form`, `Receipt`, `ID-style card`, or `Letter` with a confidence score.
4. **Extract Structured Fields:** Extracts `Full name`, `Date`, `ID number`, and `Address` into structured JSON with bounding boxes and confidence scores.
5. **Validate & Route:** Runs configurable demo validation rules and sends low-confidence or invalid fields to a **Human Review Queue**.
6. **Human-in-the-Loop & Audit Trail:** Highlights OCR bounding boxes on the document, masks sensitive IDs in UI and logs, lets reviewers approve/correct/reject fields, and records every change in SQLite.

---

## Project Structure

```text
intelligent-kyc-processing/
├── README.md                  # Setup, architecture, and run guide
├── requirements.txt           # Pinned Python dependencies (added as tested)
├── .gitignore                 # Ignores venv, DB files, uploads, external datasets
├── .env.example               # Example environment configuration
├── src/
│   ├── config.py              # App settings loader
│   ├── ocr_engine/            # OpenCV preprocessing & OCR extraction
│   ├── extraction/            # Document classifier & field extractor
│   ├── validation/            # Validation rules & confidence logic
│   ├── security/              # ID masking & audit logging
│   └── database/              # SQLite models & database helpers
├── app/                       # FastAPI backend, unified Fintech Web UI (`app/web/`), & optional Streamlit UI
├── datasets/
│   ├── sample/                # 16 core fictional synthetic KYC documents + ground_truth.json
│   ├── extended/              # Separate Telugu/bilingual synthetic evaluation samples
│   ├── dataset_info.md        # Dataset sources & licences (FUNSD, SROIE, synthetic)
│   ├── benchmark.py           # Reproducible CPU + F1 + STP benchmark runner
│   └── generate_synthetic_data.py
├── notebooks/                 # Exploratory experiments
├── models/                    # Saved lightweight model artifacts (if used)
├── tests/                     # 79 automated unit, integration, RBAC, isolation, & E2E tests
└── docs/                      # Architecture diagram, Postman collection, benchmark JSON/MD, & slides
```

---

## Local Setup (macOS Apple Silicon)

### 1. System Prerequisites (Homebrew)
Tesseract OCR is required for text extraction (and optional `tesseract-lang` adds Telugu `tel` support):

```bash
brew install tesseract
# Optional: install extra language packs including Telugu (tel)
brew install tesseract-lang
```

### 2. Python Virtual Environment & Dependencies
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## System Architecture & Technology Stack

![System Architecture](docs/architecture.png)

*(Editable architecture sources: [docs/architecture.mmd](docs/architecture.mmd) and [docs/architecture.svg](docs/architecture.svg))*

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend Dashboard** | Streamlit (`1.68.0`), Pandas (`3.1.2`) | BFSI KPIs, upload preview, BBox highlighting, review queue, audit history |
| **Backend API** | FastAPI (`0.165.2`), Pydantic (`2.14.4`), Uvicorn (`0.56.0`) | Typed REST endpoints, OpenAPI/Swagger UI (`/docs`) |
| **Image & PDF Processing** | OpenCV (`5.1.0.95`), Pillow (`13.0.0`), pypdfium2 (`5.15.2`) | Blur detection, deskewing, scaling, CLAHE contrast enhancement, PDF rendering |
| **OCR Engine** | Tesseract OCR (`5.5.5`), pytesseract (`0.3.13`) | Real word extraction, bounding boxes, and word-level confidence scores |
| **Storage & Security** | SQLite (WAL + triggers) | Masked records, parameterized SQL, magic-byte validation, immutable audit logs |

---

## Build Phases

- [x] **Phase 1:** Environment inspection & project structure
- [x] **Phase 2:** Image preprocessing & OCR engine
- [x] **Phase 3:** Document classification & field extraction
- [x] **Phase 4:** Validation engine & confidence routing
- [x] **Phase 5:** SQLite database, ID masking & audit trail
- [x] **Phase 6:** FastAPI backend API
- [x] **Phase 7:** Streamlit BFSI dashboard & human review queue
- [x] **Phase 8:** End-to-end integration, synthetic data & automated tests
- [x] **Phase 9:** Architecture diagram, presentation deck & final demo guide

---

## Phase 3: Classification & Field Extraction Approach

### Document Classification (`src/extraction/classifier.py`)
- Uses an **explainable, rule-based scorer** (not a trained ML model) over Phase 2 OCR text and simple layout cues.
- Categories: `form`, `receipt`, `id_card` (`ID-style card`), `letter`, and `unknown` (safe fallback when evidence is weak or empty).
- Combines weighted keyword/phrase rules (e.g., `subtotal`/`tax`/`invoice` for receipts; `application form`/`signature` for forms; `identity card`/`valid thru` for ID cards; `dear`/`sincerely`/`subject:` for letters) with layout signals (decimal price lines, label-value lines, compact card length, paragraph prose).
- Outputs `document_type`, a transparent `classification_confidence` derived from category dominance and rule saturation, supporting `classification_reasons`, and an `is_ambiguous` flag when two categories score closely.

### Structured Field Extraction (`src/extraction/field_extractor.py`)
- Extracts `name`, `date`, `id_number`, and `address` directly from Phase 2 `DocumentOCRResult` lines and words.
- Supports common label variations (e.g., `Full Name`, `Applicant Name`, `Cardholder Name`, `DOB`, `Date of Birth`, `Identity No`, `Demo ID`, `Residential Address`) plus safe fallbacks (letter salutations, standalone dates, multi-line addresses).
- Explicitly ignores receipt/invoice/bill/order/phone numbers so receipt numbers are never misclassified as identity numbers.
- Maps each matched value back to its exact OCR words to return real `[x1, y1, x2, y2]` bounding boxes and mean Tesseract word confidence.
- Marks fields with multiple distinct candidates as `"ambiguous"` (preserving all candidates) and unfound fields as `"missing"`.

### Illustrative JSON Output Schema
> *Note: The values below illustrate the JSON structure; real runs populate values, bounding boxes, and confidences directly from Tesseract OCR.*

```json
{
  "document_type": "form",
  "display_label": "Form",
  "classification_confidence": 0.8956,
  "classification_reasons": ["phrase: application/kyc form", "keyword: signature"],
  "classification_is_ambiguous": false,
  "classification_method": "rule_based",
  "fields": {
    "name": {
      "value": "Aarav Sharma",
      "confidence": 0.94,
      "bbox": [185, 204, 345, 223],
      "status": "extracted"
    },
    "date": {
      "value": "2026-12-08",
      "confidence": 0.96,
      "bbox": [122, 267, 253, 285],
      "status": "extracted"
    },
    "id_number": {
      "value": "KYC-104829",
      "confidence": 0.92,
      "bbox": [195, 329, 336, 347],
      "status": "extracted"
    },
    "address": {
      "value": "42 MG Road, Bengaluru 560001",
      "confidence": 0.952,
      "bbox": [55, 390, 309, 476],
      "status": "extracted"
    }
  }
}
```

### Known Limitations (Phase 3)
- Rule-based classification and regex extraction rely on printed/clean OCR text and common English label conventions; cursive handwriting or heavily stylized/unlabeled templates may return `unknown` or `missing` and require human review.
- Multi-column tables or side-by-side labels on complex forms can split lines during OCR line grouping; Phase 4 validation and Phase 7 human review are designed to catch those cases.
- Field-level F1 score against a broader labeled dataset is **pending** (will be measured and reported in Phase 8/9).

---

## Phase 4: Validation Engine & Confidence Routing

> **Demo Validation Notice:** Validation rules check formatting, calendar validity, configurable demo ID syntax, and OCR confidence only. Passing validation does **not** verify real identity or provide official banking KYC compliance.

### Document-Type Mandatory Field Rules (`src/validation/rules.py`)
Different document categories require different fields by default (configurable via `required_fields_by_type`):
- `form`: `name`, `date`, `id_number`, `address`
- `id_card`: `name`, `date`, `id_number` (`address` validated if present)
- `receipt`: `date`, `address` (`name` and `id_number` optional)
- `letter`: `name`, `date`, `address` (`id_number` optional)
- `unknown`: `name`, `date`, `id_number`, `address`

### Field & Cross-Field Checks
- **Name:** Non-empty, 2–100 characters, alphabetic characters required, no digits or placeholder strings (`N/A`, `None`).
- **Date:** Calendar validity checked via `datetime.strptime` across ISO, slash, dash, and month-name formats (rejects impossible dates like `2026-02-30`), plus checks that `Date of Birth` is not in the future.
- **Demo ID Number:** Checked against configurable `DEMO_ID_REGEX` (default `^[A-Z]{2,5}-?[0-9]{4,10}$`).
- **Address:** Minimum 8 characters, at least 2 words, and readable alphabetic characters.
- **Cross-Field Checks:** Detects identical values mistakenly copied across `name`, `id_number`, and `address`, and flags receipt/invoice numbers if mistakenly placed into `id_number`.

### Confidence Threshold & Review Routing (`src/validation/confidence.py`)
- Default confidence threshold: **`0.75`** (`CONFIDENCE_THRESHOLD` in `.env.example` / `src/config.py`).
- Evaluates the actual OCR-derived field confidence from Phase 3 (never invented).
- **Document Statuses:**
  - `auto_approved`: Supported category, all mandatory fields present and valid, no ambiguous or invalid fields, and required fields meet the confidence threshold.
  - `manual_review`: Routed to human reviewers if any mandatory field is missing, any field is ambiguous, any field fails validation, any required field has confidence below threshold, or classification is `unknown`/ambiguous.
  - `rejected`: Reserved strictly for unsupported, corrupted, or completely unreadable/blank inputs—never triggered merely by low OCR confidence.

### Known Limitations (Phase 4)
- Demo ID validation relies on configurable regex syntax and does not query external registries or checksum algorithms.
- Cross-field rules cannot detect plausible-looking typos (such as a misspelled street name) unless OCR confidence drops below threshold or a human reviewer inspects the field.

---

## Phase 5: SQLite Database, Security Controls & Audit Logging

### SQLite Database Schema (`src/database/models.py`, `src/database/db.py`)
- **`documents`:** Stores safe document metadata (`document_ref_id`, sanitized `filename`, `file_type`, `mime_type`, `file_size_bytes`, `page_count`), classification outcome, `processing_status`, `review_status`, measured CPU timings, and UTC timestamps. **Does not store uploaded images.**
- **`extracted_fields`:** Stores field-level extraction, validation, and review statuses per `document_ref_id`. Sensitive `id_number` values are **always masked** (e.g., `******4829`) before insertion; **raw ID numbers are never stored in SQLite**.
- **`audit_logs`:** Stores append-only event history (`document_ref_id`, `action_type`, `actor_id`, `field_name`, masked `before_value_masked` / `after_value_masked`, sanitized JSON `details`, `created_at`).
- **SQL Safety:** All database queries use parameterized `?` placeholders and indexed lookups (`idx_documents_status`, `idx_extracted_fields_doc`, `idx_extracted_fields_review`, `idx_audit_logs_doc`).

### Security Measures Implemented (`src/security/`)
- **Sensitive Value Masking (`masking.py`):** `mask_id_number()` masks leading characters (keeping only trailing 2–4 chars), `sanitize_fields_for_persistence()` masks ID values and candidate lists before persistence, and `SensitiveDataFilter` scrubs recognizable ID patterns from Python logs.
- **Upload & Path Validation (`file_validator.py`):** Checks extension allow-lists, size limits, magic-byte signatures (`JPEG`, `PNG`, `PDF`) against declared extensions/MIME types, sanitizes filenames, blocks path traversal via `validate_safe_path()`, and deletes temporary files cleanly via `safe_temp_file()`.
- **Configuration Hygiene:** Settings live in environment variables (see `.env.example`, which contains no real secrets).

### Audit Logging Workflow (`src/security/audit.py`)
- Initial processing automatically records `DOCUMENT_PROCESSED` (or `DOCUMENT_REJECTED`).
- Human reviewer decisions (`approved`, `corrected`, `rejected`) validate corrections and record `REVIEW_APPROVED`, `REVIEW_CORRECTED`, or `REVIEW_REJECTED` with masked before/after values and reviewer IDs.
- SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers (`trg_audit_logs_no_update`, `trg_audit_logs_no_delete`) prevent modification or deletion of historical audit entries.

### Limitations & Remaining Security Risks
- **Demo Scope Only:** This hackathon prototype uses local SQLite without database-level encryption at rest, without user authentication / role-based access control (RBAC), and without TLS termination.
- **Not Production BFSI Security:** Do not deploy with real customer PII or real identity documents without adding authenticated access control, encrypted storage, secret management, and legal compliance review.

### Setup & Testing (Phases 1–6)
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
pytest -v
```

---

## Phase 6: FastAPI Backend API (`app/main.py`, `app/schemas.py`)

### Running the API Server
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Once running, open **Interactive Swagger UI** at `http://127.0.0.1:8000/docs`.

### API Endpoints
| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health` | Backend, SQLite, and Tesseract OCR health status |
| `POST` | `/process` | Upload `JPG`/`JPEG`/`PNG`/`PDF`, run OCR + extraction + validation, save masked result |
| `GET` | `/documents` | List processed documents (filterable by `processing_status`, `review_status`) |
| `GET` | `/documents/{document_id}` | Retrieve a single masked document record |
| `GET` | `/review-queue` | Retrieve documents currently awaiting human review |
| `POST` | `/documents/{document_id}/review` | Approve, correct, or reject a field and record an immutable audit event |
| `GET` | `/metrics` | Summary document counts and measured CPU processing speed |
| `GET` | `/audit-logs` | Retrieve immutable masked audit history |

### Example `curl` Commands
```bash
# 1. Check health
curl http://127.0.0.1:8000/health

# 2. Upload and process a synthetic sample document
curl -X POST http://127.0.0.1:8000/process \
  -F "file=@datasets/sample/sample_form.png"

# 3. Check summary metrics
curl http://127.0.0.1:8000/metrics
```

---

## Phase 7: Streamlit BFSI Dashboard & Human Review Interface (`app/dashboard.py`, `app/review.py`, `app/api_client.py`)

### Architecture
- The Streamlit UI communicates **exclusively via HTTP** (`KYCApiClient` in `app/api_client.py`) with the FastAPI backend (`API_BASE_URL`, defaulting to `http://127.0.0.1:8000`).
- Streamlit never connects directly to SQLite or duplicates OCR/validation logic.
- Uploaded document previews are held in browser session memory only for bounding-box visualization and are never persisted in SQLite.

### Running the Full Application (2 Terminals)
**Terminal 1 — Start the FastAPI backend:**
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Start the Streamlit dashboard:**
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
streamlit run app/dashboard.py
```

Open `http://localhost:8501` in your browser to access:
- **Overview & Metrics:** KPI cards, real `/metrics` CPU timings, status/category charts, and recent activity.
- **Upload & Process:** Upload `JPG`/`JPEG`/`PNG`/`PDF` or test included synthetic samples, view annotated OCR bounding boxes, and inspect masked extracted fields.
- **Human Review Queue:** Inspect flagged documents, preview highlighted bounding boxes, and submit `approved`, `corrected`, or `rejected` decisions to FastAPI.
- **Audit History:** View immutable, masked audit events from `/audit-logs`.

---

## Phase 8: Benchmarking, Security Audit & Deployment Readiness

### Measured Benchmark Results (16-Document / 17-Page Synthetic Suite, Apple M2 CPU)
See the full report in [docs/test_report.md](docs/test_report.md).

- **Classification Accuracy (separate from Field F1):** `100.0%` (`16/16`)
- **Field-Level Precision / Recall / F1 (Proposed System):** `0.9815` / `0.9636` / **`0.9725`**
- **Straight-Through Processing (STP) on Valid Complete Docs:** **`91.67%`** (`11/12`, up from `83.33%` baseline without advanced OpenCV preprocessing)
- **Human Review Rate (All 16 Docs):** **`31.25%`** (`5/16`, down from `37.50%` baseline; includes 4 intentionally incomplete/invalid docs)
- **Measured CPU Latency & Throughput (Apple M2):** **`0.1676 s/page`** average (`0.2077 s` max), **`301.28 pages/min`** (target `< 3.0 s/page` met; Tesseract OCR is ~89% of CPU time)
- **External Datasets (FUNSD / SROIE):** **Pending** (not bundled due to external licences)

### Re-generate Synthetic Data & Run Benchmark
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
python -m datasets.generate_synthetic_data
python -m datasets.benchmark
pytest -v
```

### Security Audit & Deployment Readiness
- See [docs/deployment_and_security.md](docs/deployment_and_security.md) for verified security controls (ID masking, log scrubbing, magic-byte validation, parameterized SQL, append-only SQLite audit triggers, WAL mode) and mandatory production requirements before public deployment (OAuth2/JWT reviewer auth, TLS, persistent storage / PostgreSQL, database encryption at rest).

---

## Phase 9: Hackathon Submission Assets, Screenshots & Future Scope

### Submission Artifacts (`docs/`)
- **System Architecture Diagram:** [docs/architecture.png](docs/architecture.png) (editable sources: [docs/architecture.mmd](docs/architecture.mmd), [docs/architecture.svg](docs/architecture.svg))
- **Hackathon Presentation (10 Slides):** [docs/presentation.pptx](docs/presentation.pptx) and [docs/presentation.pdf](docs/presentation.pdf)
- **Live Demo Walkthrough:** [docs/demo_guide.md](docs/demo_guide.md)
- **Benchmark & Test Report:** [docs/test_report.md](docs/test_report.md)
- **Security & Deployment Readiness:** [docs/deployment_and_security.md](docs/deployment_and_security.md)

### Live Portals & Demo Views
- **Public Demo / Visitor Portal (`https://intelligent-kyc-platform.onrender.com/`):** Live sample selector, Canvas bounding-box overlay, masked outputs, and benchmark transparency cards.
- **Customer Portal (`https://intelligent-kyc-platform.onrender.com/customer`):** Server-isolated document upload, processing status, field inspection, and personal history.
- **Reviewer & Admin Portal (`https://intelligent-kyc-platform.onrender.com/reviewer`):** Operations KPIs, classification charts, human review queue, immutable audit history, and admin user management.

### Limitations & Future Scope
- **Dataset & OCR Scope:** Synthetic benchmarks evaluate 16 fictional printed documents (17 pages) plus 2 separate Telugu/bilingual synthetic samples; real-world camera glare, shadows, handwriting, and complex multi-column forms remain untested (`FUNSD` and `SROIE` are **Pending** due to external licences). Local macOS without `tesseract-lang` lacks `tel` (safely triggering `eng` fallback and `manual_review`), whereas the deployed Docker container includes `tesseract-ocr-tel`.
- **Free-Tier Hosting & Persistence Limitations:** The public Render Free deployment (`plan: free`, `512 MB` RAM, shared vCPU) spins down after inactivity (cold start ~30–50 s), exhibits higher shared-CPU latency (~`2.7–3.2 s/doc` vs `0.1676 s/page` locally), and uses ephemeral `/tmp/kyc_records.db` SQLite storage that resets on container restart/redeploy. Rate limiting and token revocation live in single-worker (`--workers 1`) memory.
- **Compliance & Security Scope:** Hackathon prototype only — not an official banking KYC or government ID verification system. Production deployment requires encrypted managed PostgreSQL, persistent object/DB storage, Redis-backed rate limiting/revocation, and formal compliance review.
- **Future Scope:** Evaluate against locally downloaded FUNSD/SROIE subsets, add a lightweight transformer fallback (`LayoutLM` / `Donut`) for unlabeled layouts, and migrate persistence to managed PostgreSQL.

### Live Deployment & GitHub Repository
- **Public Demo Website:** https://intelligent-kyc-platform.onrender.com/
- **Customer Portal:** https://intelligent-kyc-platform.onrender.com/customer
- **Reviewer / Admin Portal:** https://intelligent-kyc-platform.onrender.com/reviewer
- **API Health Check:** https://intelligent-kyc-platform.onrender.com/health
- **Repository URL:** https://github.com/parigalajashwanth-alt/intelligent-kyc-document-processing
- **Default Branch:** `main`

---

## Phase 10A / 10B: Three-Portal Fintech Web App, RBAC, Telugu OCR & Deployment

- **Unified Fintech Web Platform (`app/web/` served by FastAPI):**
  - **Public Demo / Visitor Portal (`/` and `/demo`):** Product overview, 4-stage pipeline walkthrough, live benchmark summary, interactive synthetic-sample selector (`GET /public/samples`, `GET /public/samples/{name}/preview`, `POST /public/process-sample`), HTML5 Canvas bounding-box overlay, and masked outputs — strictly isolated from persisted user/reviewer SQLite tables.
  - **Customer / User Portal (`/customer`):** Dedicated customer login & self-registration (`POST /auth/register`, strictly hardcoded to `role="customer"`, rejecting privilege escalation), document upload & progress bar (`POST /process`), server-enforced owner isolation (`GET /documents`, `GET /documents/{id}`, `GET /customer/metrics` return `403` on cross-customer access), extracted field preview, and personal submission history.
  - **Private Admin / Reviewer Portal (`/reviewer`, `/admin`):** Protected operations dashboard (`GET /admin/analytics`), human-in-the-loop review queue (`GET /review-queue`, `POST /documents/{id}/review` with `approved`/`corrected`/`rejected`), immutable audit history (`GET /audit-logs`), and admin-only user/reviewer management (`GET/POST/PATCH /admin/users`).
- **Telugu (`tel`) OCR & Safe Fallback:** `Dockerfile` installs both `tesseract-ocr-eng` and `tesseract-ocr-tel`; `classifier.py`, `field_extractor.py`, and `rules.py` support Telugu labels and Unicode script. When `tel` is unavailable in an environment, `resolve_ocr_languages_with_status()` falls back safely to `eng`, sets `language_fallback_used=True`, and routes to `manual_review`.
- **Postman Collection & Environment:** Importable [docs/postman_collection.json](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/docs/postman_collection.json) and [docs/postman_environment.json](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/docs/postman_environment.json) covering all public, customer, reviewer, admin, and negative security checks.
- **Reproducible Benchmarks:** JSON report at [docs/benchmark_report.json](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/docs/benchmark_report.json) and Markdown report at [docs/test_report.md](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/docs/test_report.md) (`100%` classification accuracy, `0.9725` Field F1, `91.67%` STP on valid complete docs, `31.25%` human review rate overall, `0.1676 s/page` avg Apple M2 CPU, `301.28 pages/min`; FUNSD/SROIE external datasets remain **Pending**).
- **Deployment Files:** [Dockerfile](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/Dockerfile), [render.yaml](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/render.yaml) (`plan: free`), [.streamlit/config.toml](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/.streamlit/config.toml), and [.streamlit/secrets.toml.example](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/.streamlit/secrets.toml.example).
- **Local Demo Account Setup:** Generate password hashes interactively (never commit plaintext secrets) with `python -m src.security.auth` and set `CUSTOMER_USERNAME`/`CUSTOMER_PASSWORD_HASH`, `REVIEWER_USERNAME`/`REVIEWER_PASSWORD_HASH`, `ADMIN_USERNAME`/`ADMIN_PASSWORD_HASH`, and `SESSION_SECRET_KEY` in `.env` or deployment environment variables.
- **Full Security & Deployment Guide:** [docs/deployment_and_security.md](file:///Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing/docs/deployment_and_security.md).
