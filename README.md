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
├── app/                       # FastAPI backend & Streamlit dashboard
├── datasets/
│   ├── sample/                # Synthetic demo KYC documents
│   ├── dataset_info.md        # Dataset sources & licences (FUNSD, SROIE, synthetic)
│   └── generate_synthetic_data.py
├── notebooks/                 # Exploratory experiments
├── models/                    # Saved lightweight model artifacts (if used)
├── tests/                     # Automated unit & integration tests
└── docs/                      # Architecture diagram, slides, and test report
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

### 2. Python Virtual Environment
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
```

*(Dependencies will be installed and pinned in `requirements.txt` starting in Phase 2.)*

---

## Build Phases

- [x] **Phase 1:** Environment inspection & project structure
- [x] **Phase 2:** Image preprocessing & OCR engine
- [x] **Phase 3:** Document classification & field extraction
- [x] **Phase 4:** Validation engine & confidence routing
- [x] **Phase 5:** SQLite database, ID masking & audit trail
- [x] **Phase 6:** FastAPI backend API
- [x] **Phase 7:** Streamlit BFSI dashboard & human review queue
- [ ] **Phase 8:** End-to-end integration, synthetic data & automated tests
- [ ] **Phase 9:** Architecture diagram, test report & final demo guide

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
