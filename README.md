# VeriFlow KYC — Intelligent BFSI Document Processing

An automated, privacy-first **Know Your Customer (KYC)** document processing prototype built for Banking, Financial Services, and Insurance (BFSI) workflows. Powered by OpenCV, Tesseract OCR (`eng` + `tel`), explainable rule-based extraction and validation, pixel-level ID/VID redaction, PBKDF2 authentication with RBAC, and a unified three-portal FastAPI web application deployed at https://intelligent-kyc-platform.onrender.com.

> **Disclaimer (Synthetic & Educational Prototype)**
> This system processes **synthetic and fictional documents only**. It does **not** perform official Aadhaar verification, UIDAI integration, government identity checks, or certified banking KYC compliance.

---

## Key Capabilities

1. **Three-Portal Architecture (`app/web/` served by FastAPI):**
   - **Public Demo (`/` and `/demo`):** Strictly isolated sandbox using allow-listed synthetic samples with client-side + server-side pixel redaction; runs are never written to user or reviewer databases.
   - **Customer Portal (`/customer`):** Authenticated customer document upload (`JPG`, `JPEG`, `PNG`, `PDF`), client-side bounding-box & pixel-redacted preview, masked field inspection, and server-scoped personal submission history.
   - **Reviewer & Admin Portal (`/reviewer` and `/admin`):** Operations KPI dashboard, human-in-the-loop review queue, immutable masked audit history, and Admin-only account management.
2. **Authentication, RBAC & Data Isolation:** PBKDF2-HMAC-SHA256 (`310,000` iterations) password hashing, HMAC-SHA256 signed bearer tokens with TTL and `/auth/logout` revocation, three distinct roles (`customer`, `reviewer`, `admin`), hardcoded `customer`-only self-registration, and server-enforced customer data isolation (`403` on cross-owner access).
3. **English + Telugu OCR & Bilingual Extraction:** Supports `eng`, `tel`, and `eng+tel` Tesseract OCR (installed in Docker via `tesseract-ocr-eng` and `tesseract-ocr-tel`) with safe fallback to `eng` and automatic `manual_review` routing when `tel` is unavailable locally.
4. **Aadhaar-Style Synthetic Card & Standard KYC Processing:** Classifies documents into `form`, `receipt`, `id_card`, `letter`, or `unknown`, and extracts canonical `name`, `date` (including `DOB` and partial `Year of Birth` / `YOB`), `id_number` (12-digit grouped synthetic IDs, 16-digit VIDs, and prefixed demo IDs), and `address` (including `C/O`, `S/O`, `D/O`, `W/O` multi-line layouts and bilingual `English / Telugu:` labels) with real Tesseract confidence scores and `[x1, y1, x2, y2]` bounding boxes.
5. **Defense-in-Depth Masking & Pixel Redaction:** Masks IDs and VIDs across UI tables, HTML5 Canvas and Pillow preview pixels, API JSON responses, validation error messages, Python logs, and SQLite audit history triggers.
6. **Human-in-the-Loop & Immutable Audit Trail:** Routes uncertain, missing, ambiguous, partial-date (`YOB`), or policy-failing fields to `manual_review`; lets reviewers approve, correct, or reject fields (`approved`/`corrected`/`rejected`) with append-only SQLite audit logging.

---

## Live Deployment & Repository

- **Public Demo Portal:** https://intelligent-kyc-platform.onrender.com/
- **Customer Portal:** https://intelligent-kyc-platform.onrender.com/customer
- **Reviewer & Admin Portal:** https://intelligent-kyc-platform.onrender.com/reviewer
- **API Health Check:** https://intelligent-kyc-platform.onrender.com/health
- **GitHub Repository (`main`):** https://github.com/parigalajashwanth-alt/intelligent-kyc-document-processing
- **Deployment Target:** Render Free Tier (`render.yaml` with `plan: free`, non-root Docker container with English + Telugu Tesseract)

---

## Three-Portal Architecture

```text
                        ┌─────────────────────────────────────────┐
                        │   FastAPI Unified Server (app/main.py)  │
                        │  Serves UI (app/web/) + REST API + Auth │
                        └──────┬───────────────┬────────────┬─────┘
                               │               │            │
             ┌─────────────────▼──┐   ┌────────▼────────┐  ┌▼──────────────────────┐
             │ Public Demo (/)    │   │ Customer Portal │  │ Reviewer & Admin      │
             │ • Allow-listed     │   │ (/customer)     │  │ (/reviewer, /admin)   │
             │   samples only     │   │ • Upload files  │  │ • Operations KPIs     │
             │ • Server-redacted  │   │ • Canvas redac- │  │ • Review Queue        │
             │   PNG preview      │   │   ted preview   │  │ • Immutable Audit Log │
             │ • Never persisted  │   │ • Owner-scoped  │  │ • Admin User Mgmt     │
             └────────────────────┘   │   history (403  │  └──────────┬────────────┘
                                      │   isolation)    │             │
                                      └────────┬────────┘             │
                                               ▼                      ▼
                                      ┌──────────────────────────────────┐
                                      │ OpenCV + Tesseract (eng / tel)   │
                                      │ Classifier + Field Extractor     │
                                      │ Confidence Router + ID Masking   │
                                      └────────────────┬─────────────────┘
                                                       ▼
                                      ┌──────────────────────────────────┐
                                      │ SQLite (WAL + Immutable Audit    │
                                      │ Triggers, Masked Fields Only)    │
                                      └──────────────────────────────────┘
```

*(Editable architecture diagram sources from earlier build documentation remain available at [docs/architecture.png](docs/architecture.png), [docs/architecture.mmd](docs/architecture.mmd), and [docs/architecture.svg](docs/architecture.svg). An optional secondary Streamlit dashboard is also included in `app/dashboard.py` and communicates solely over HTTP via `app/api_client.py`.)*

---

## Technology Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **Web Frontend** | HTML5, CSS3, Vanilla JS, Canvas (`app/web/`) | Three-portal UI (`/`, `/customer`, `/reviewer`) and pixel-redacted bbox previews |
| **Optional Alt UI** | Streamlit (`1.68.0`), Pandas (`3.1.2`), Altair (`6.4.0`) | Optional local operator dashboard over REST (`app/dashboard.py`, `app/review.py`) |
| **Backend API** | FastAPI (`0.165.2`), Pydantic (`2.14.4`), Uvicorn (`0.56.0`) | Typed REST endpoints, PBKDF2/HMAC auth middleware, rate limiting, Swagger (`/docs` in dev) |
| **Image & PDF Pipeline** | OpenCV (`5.1.0.95`), Pillow (`13.0.0`), pypdfium2 (`5.15.2`) | Blur detection, deskewing, scaling, CLAHE contrast enhancement, PDF rasterization, Pillow redaction |
| **OCR Engine** | Tesseract OCR (`tesseract-ocr-eng`, `tesseract-ocr-tel`), pytesseract (`0.3.13`) | Bilingual English/Telugu word extraction, bounding boxes, and word-level confidences |
| **Storage & Security** | SQLite (WAL + `BEFORE UPDATE/DELETE` triggers), PBKDF2-HMAC-SHA256 | Parameterized SQL, masked persistence, immutable audit logs, magic-byte file checks |

---

## Security, Privacy & Authentication Controls

### Authentication & Role-Based Access Control (`src/security/auth.py`, `app/main.py`)
- **Password Hashing:** All environment-configured and database-managed accounts use `pbkdf2_sha256` with `310,000` iterations, random 16-byte salts, and constant-time digest verification (`hmac.compare_digest`). Interactive hash generation (`python -m src.security.auth`) uses `getpass` so passwords are not echoed or committed.
- **Session Tokens & Revocation:** `POST /auth/login` issues HMAC-SHA256 signed bearer tokens (`SESSION_SECRET_KEY`, configurable `SESSION_TTL_MINUTES` defaulting to `60`). `POST /auth/logout` revokes the token's unique `jti` immediately, causing subsequent requests with that token to return `401`.
- **Roles & Access Control (RBAC):**
  - `customer`: Can process documents (`POST /process`) and view only their own records/metrics (`GET /documents`, `GET /documents/{document_id}`, `GET /customer/metrics`). Cross-customer access returns `403`, and reviewer/admin routes return `403`.
  - `reviewer`: Accesses `GET /review-queue`, `POST /documents/{document_id}/review`, `GET /metrics`, and `GET /audit-logs`; blocked (`403`) from `/admin/*` endpoints.
  - `admin`: Full reviewer permissions plus `GET /admin/analytics` and `GET/POST/PATCH /admin/users` (account responses never expose PBKDF2 password hashes).
- **Customer-Only Self-Registration:** `POST /auth/register` strictly assigns `role="customer"`, rejecting attempts to self-register as `reviewer` or `admin`.

### Privacy, Masking & Pixel-Level Redaction (`src/security/masking.py`, `app/review.py`, `app/web/app.js`)
- **Identifier Masking Everywhere:** Masks 12-digit Aadhaar-style IDs (`**** **** 7890`), 16-digit VIDs (`**** **** **** 4400`), and prefixed demo IDs (`******4829`) across API JSON payloads, non-ID field leakage checks, reviewer correction error messages (`HTTP 400`), Python log filters (`SensitiveDataFilter`), and SQLite records (`sanitize_fields_for_persistence`). Masking is idempotent so audit log transitions preserve formatting cleanly.
- **Pixel-Level Preview Redaction:**
  - **Public Demo previews:** `GET /public/samples/{sample_name}/preview` detects `sensitive_bboxes` server-side via `find_sensitive_ocr_bboxes()` and paints opaque dark redaction bars (`redact_sensitive_regions()`) before serving PNG bytes, then clears in-memory preview arrays.
  - **Browser Canvas previews (`drawBboxOverlay`):** Public Demo, Customer Upload, Reviewer Upload, and Reviewer Inspection views draw opaque `#0f172a` redaction boxes with masked labels over every detected 12-digit ID, 16-digit VID, and demo ID region before rendering field bounding boxes.
  - **No Permanent Image Storage:** Uploaded document images remain in browser session memory only and are never written permanently to SQLite or disk (`safe_temp_file` cleans temporary processing buffers even on error).
- **Input, SQL & Audit Hardening:** Magic-byte verification (`JPEG`, `PNG`, `PDF`), file-size cap (`MAX_FILE_SIZE_MB`, default `5 MB`), path-traversal protection (`validate_safe_path`), parameterized SQL queries, IP-based login/public rate limiting (`src/security/rate_limit.py`), sanitized production `500` error responses, and SQLite triggers (`trg_audit_logs_no_update`, `trg_audit_logs_no_delete`) preventing modification or deletion of audit history.

---

## Document Pipeline: Telugu OCR, Aadhaar-Style Extraction & Human Review

### 1. Preprocessing & Multilingual OCR (`src/ocr_engine/`)
- Validates magic bytes and renders multi-page PDFs (up to `MAX_PAGES`) or images via OpenCV / `pypdfium2`.
- Performs Laplacian blur scoring, perspective/skew correction, upscaling, and optional CLAHE contrast enhancement.
- Calls `resolve_ocr_languages_with_status()` to check installed Tesseract packs: when `tel` or `eng+tel` is requested in an environment without `tesseract-ocr-tel`, it safely falls back to `eng`, sets `language_fallback_used=True`, and flags the document for `manual_review`. Both local tests and the deployed Docker container verify bilingual `eng+tel` execution when `tel` is present.

### 2. Classification & Aadhaar-Style Field Extraction (`src/extraction/`)
- **Rule-Based Classifier (`classifier.py`):** Scores `form`, `receipt`, `id_card`, `letter`, and `unknown` using transparent weighted rules. For Aadhaar-style cards, combines English/Telugu keyword rules (`aadhaar`/`uidai`, `vid`/`virtual id`, `year of birth`/`yob`, `male`/`female`/`transgender`, `government of`, Telugu cues `ఆధార్`, `విఐడి`, `పుట్టిన సంవత్సరం`, `పురుషుడు`, `స్త్రీ`, `భారత ప్రభుత్వం`) with 12/16-digit grouped ID layout cues (`_has_grouped_id_pattern`).
- **Bilingual & Layout-Aware Extractor (`field_extractor.py`):**
  - Recognizes bilingual slash labels (`పేరు / Name:`, `పుట్టిన తేదీ / DOB:`, `పుట్టిన సంవత్సరం / Year of Birth:`, `ఆధార్ సంఖ్య / UID:`, `చిరునామా / Address:`).
  - Handles unlabeled Aadhaar-style ID-card layouts (person name directly above `DOB`/`YOB`, after `To`, or above `C/O`/`S/O`/`D/O`/`W/O`).
  - Extracts canonical `name`, `date` (full dates plus partial `Year of Birth` / `YOB`), `id_number` (prefixed demo IDs, grouped 12-digit IDs, and 16-digit VIDs while ignoring enrolment/receipt/invoice/phone numbers), and multi-line `address` (up to 5 lines stopping cleanly before ID/VID numbers).
  - Preserves exact OCR word confidence and `[x1, y1, x2, y2]` bounding box coordinates for every field, plus `sensitive_bboxes` for every ID/VID token on the page.

### 3. Validation, Manual-Review Routing & Audit Workflow (`src/validation/`, `src/security/audit.py`)
- Enforces category-specific mandatory fields (`form`: 4 fields; `id_card`: `name`, `date`, `id_number`; `receipt`: `date`, `address`; `letter`: `name`, `date`, `address`).
- Validates calendar dates, future DOB constraints, partial `year_of_birth` bounds, address length/word count, cross-field duplication, and configurable `DEMO_ID_REGEX` / synthetic 12- and 16-digit formats (rejecting repeated single-digit placeholders like `0000 0000 0000`).
- Routes to `manual_review` whenever any required field is below `CONFIDENCE_THRESHOLD` (`0.75`), missing, ambiguous, invalid, `language_fallback_used=True`, or partial date (`Year of Birth` only). *(Note: When `DEMO_ID_REGEX` is set to `^[A-Z]{2,5}-?[0-9]{4,10}$` in deployment env vars, synthetic 12-digit IDs are extracted with masked values and safely routed to `manual_review` for human confirmation.)*
- Reviewers inspect flagged fields and bounding boxes, submit `approved`, `corrected`, or `rejected` decisions (`POST /documents/{document_id}/review`), and generate immutable masked `REVIEW_APPROVED` / `REVIEW_CORRECTED` / `REVIEW_REJECTED` audit records.

---

## Project Structure

```text
intelligent-kyc-processing/
├── README.md                           # Architecture, capabilities, benchmarks & run guide
├── Dockerfile                          # Non-root Python 3.13 container + tesseract-ocr (eng + tel)
├── render.yaml                         # Render Free-tier blueprint (ephemeral /tmp SQLite)
├── requirements.txt                    # Pinned Python dependencies
├── .env.example                        # Safe environment template (no secrets or hashes)
├── app/
│   ├── main.py                         # FastAPI routes, RBAC/isolation enforcement, static UI hosting
│   ├── schemas.py                      # Pydantic request/response schemas + SensitiveRegionSchema
│   ├── review.py                       # Server-side Pillow pixel redaction & bbox drawing helpers
│   ├── api_client.py                   # HTTP client for optional Streamlit UI
│   ├── dashboard.py                    # Optional secondary Streamlit operator UI
│   └── web/                            # Unified Three-Portal HTML/CSS/JS Fintech Web UI
├── src/
│   ├── config.py                       # Environment-based settings & account loader
│   ├── ocr_engine/                     # OpenCV preprocessing, PDF rasterization & Tesseract OCR
│   ├── extraction/                     # Rule-based classifier, bilingual extractor & sensitive bbox finder
│   ├── validation/                     # Mandatory/syntax rules & confidence/YOB manual-review router
│   ├── security/                       # PBKDF2 auth, token revocation, ID/log masking, file checks, rate limit, audit
│   └── database/                       # SQLite WAL schema, immutable audit triggers & masked CRUD
├── datasets/
│   ├── sample/                         # 16 core fictional synthetic KYC docs (17 pages) + ground_truth.json
│   ├── extended/                       # Synthetic Telugu & bilingual evaluation docs + ground_truth.json
│   ├── dataset_info.md                 # Dataset provenance & licence notes (FUNSD, SROIE, synthetic)
│   ├── benchmark.py                    # Reproducible classification, Field F1, STP & CPU runner
│   └── generate_synthetic_data.py      # Deterministic fictional KYC sample generator
├── tests/                              # 82 automated unit, RBAC, isolation, redaction & E2E tests
└── docs/                               # Benchmark JSON/MD, security guide, Postman collection, slides
```

---

## Benchmarks & Test Results (Commit `5e1236d`)

### Automated Test Suite
```bash
pytest -v
```
- **Latest Verified Result:** **`82 passed`** (0 failed, 0 skipped), covering OCR preprocessing, bilingual English/Telugu classification & extraction, Aadhaar-style synthetic ID/VID recognition, partial YOB manual-review routing, pixel-level redaction verified via re-OCR, log/error/audit masking, RBAC, customer data isolation, and end-to-end API flows.

### Reproducible Synthetic Benchmark (`python -m datasets.benchmark`)
Measured on the 16-document (17-page) synthetic evaluation suite (`datasets/sample/`) on Apple M2 CPU (full report in [docs/test_report.md](docs/test_report.md) and [docs/benchmark_report.json](docs/benchmark_report.json)):

| Metric | Proposed System | Notes |
| :--- | :---: | :--- |
| **Classification Accuracy** | **`100.0%` (`16/16`)** | Evaluated separately from field F1 across `form`, `receipt`, `id_card`, `letter` |
| **Synthetic Field-Level F1 (Micro)** | **`0.9725`** | Precision `0.9815`, Recall `0.9636` across `name`, `date`, `id_number`, `address` |
| **STP on Valid Complete Docs** | **`91.67%` (`11/12`)** | Up from `83.33%` baseline without advanced OpenCV preprocessing |
| **Human Review Rate (All 16 Docs)** | `31.25%` (`5/16`) | Includes 4 intentionally incomplete or invalid test cases |
| **Local Avg CPU Speed (Apple M2)** | `0.1676 s/page` | `301.28 pages/min` (`0.2077 s` max) |
| **Telugu Extended Suite (`datasets/extended/`)** | Evaluated | Local macOS without `tel` triggers `eng` fallback + `manual_review`; Docker container with `tesseract-ocr-tel` executes `eng+tel` end-to-end (`auto_approved` on clean bilingual ID card) |
| **FUNSD / SROIE External Datasets** | **Pending** | External dataset benchmarks are not yet executed (licences prevent bundling) |

---

## API Overview (`app/main.py`)

| Scope / Role | Method & Endpoint | Purpose |
| :--- | :--- | :--- |
| **Public** | `GET /health` | Service health, SQLite readiness, and installed Tesseract languages |
| **Public Demo** | `GET /public/samples`, `GET /public/samples/{sample_name}/preview`, `POST /public/process-sample`, `GET /public/benchmarks` | Allow-listed sample catalog, server-redacted PNG previews, isolated demo OCR, and benchmark metrics |
| **Auth** | `POST /auth/login`, `POST /auth/register`, `POST /auth/logout`, `GET /auth/me` | PBKDF2 login, `customer`-only registration, immediate token revocation, current user info |
| **Customer+** | `POST /process`, `GET /documents`, `GET /documents/{document_id}`, `GET /customer/metrics` | Authenticated processing and owner-scoped masked records (`403` across customers) |
| **Reviewer+** | `GET /review-queue`, `POST /documents/{document_id}/review`, `GET /metrics`, `GET /audit-logs` | Human review queue, field approve/correct/reject decisions, system metrics, immutable audit history |
| **Admin Only** | `GET /admin/analytics`, `GET /admin/users`, `POST /admin/users`, `PATCH /admin/users/{username}` | Platform analytics and masked user/reviewer management (`403` for non-admin roles) |
| **Web UI** | `GET /`, `/demo`, `/customer`, `/reviewer`, `/admin` | Unified three-portal web pages (`app/web/`) |

### Quick Local `curl` Verification (Authenticated)
```bash
# 1. Public health check & isolated sample run (no auth required)
curl http://127.0.0.1:8000/health
curl -X POST http://127.0.0.1:8000/public/process-sample \
  -H "Content-Type: application/json" \
  -d '{"sample_name":"sample_id_card.png","languages":"eng"}'

# 2. Authenticate as a customer (using credentials configured in .env) and process a synthetic file
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"customer_demo","password":"<YOUR_CONFIGURED_PASSWORD>"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

curl -X POST "http://127.0.0.1:8000/process?languages=eng" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@datasets/sample/sample_form.png"
```

---

## Local Setup & Running

### 1. System Prerequisites
Install Tesseract OCR (with optional `tesseract-lang` for local Telugu `tel` OCR):
```bash
# macOS (Homebrew)
brew install tesseract
brew install tesseract-lang   # Optional: adds Telugu (tel) tessdata
```

### 2. Environment & Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Generate password hashes interactively without exposing plaintext credentials (`SESSION_SECRET_KEY` and `*_PASSWORD_HASH` stay in `.env` or deployment secret variables only):
```bash
python -m src.security.auth
```

### 3. Run the Application & Tests
```bash
# Unified Web Platform (Public Demo, Customer, Reviewer/Admin) + FastAPI API
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Optional: Secondary Streamlit dashboard (separate terminal)
streamlit run app/dashboard.py

# Full automated test suite (82 tests) and synthetic benchmark
pytest -v
python -m datasets.benchmark
```

---

## Remaining Limitations & Future Scope

- **Pending External Datasets:** Evaluation on **FUNSD** and **SROIE** remains **pending** (not bundled due to external research/competition licensing in [datasets/dataset_info.md](datasets/dataset_info.md)).
- **Synthetic Benchmark Scope:** Current accuracy (`100%` classification, `0.9725` Field F1, `91.67%` STP) is measured on synthetic printed documents; real-world camera glare, heavy distortion, cursive handwriting, and dense multi-column layouts remain harder edge cases.
- **Render Free-Tier Constraints:** Deployed Free-tier instances (`plan: free`, `512 MB` RAM, shared vCPU) spin down on inactivity (~`30–50 s` cold start), use ephemeral `/tmp/kyc_records.db` SQLite storage that resets across restarts/redeploys, and store token revocations and rate-limit buckets in single-worker (`--workers 1`) memory.
- **CPU Performance Variance:** OCR throughput differs substantially between dedicated local CPUs (`0.1676 s/page` on Apple M2) and constrained shared cloud vCPUs (~`2.2–3.2 s/doc` observed on Render Free tier with `OMP_THREAD_LIMIT=1`).
- **Not Certified KYC / Aadhaar Compliance:** This prototype does **not** perform official Aadhaar/UIDAI verification, government registry lookups, encrypted managed database storage at rest, or regulated BFSI KYC compliance.
- **Planned Enhancements:** Run external FUNSD/SROIE evaluations locally, add a lightweight document-transformer fallback for complex unlabeled layouts, and migrate persistence/revocation from ephemeral SQLite + process memory to managed PostgreSQL and Redis for production deployments.

---

## Project Evolution & Reference Artifacts

| Milestone | Scope Implemented |
| :--- | :--- |
| **Phases 1–5** | Environment setup, OpenCV preprocessing + Tesseract OCR, rule classifier & extractor, validation/confidence routing, SQLite WAL schema, ID masking, log scrubbing, immutable audit triggers |
| **Phases 6–9** | FastAPI REST backend, optional Streamlit operator UI, 16-doc synthetic benchmark (`0.9725` F1), submission assets ([docs/architecture.png](docs/architecture.png), [docs/presentation.pdf](docs/presentation.pdf), [docs/demo_guide.md](docs/demo_guide.md), [docs/test_report.md](docs/test_report.md), [docs/deployment_and_security.md](docs/deployment_and_security.md)) |
| **Phase 10A/10B** | Unified 3-portal fintech web app (`app/web/`), PBKDF2 + RBAC + customer isolation + logout revocation, Docker Telugu (`eng+tel`) OCR & fallback routing, Postman suite ([docs/postman_collection.json](docs/postman_collection.json)), Render deployment |
| **Commit `5e1236d`** | Synthetic Aadhaar-style card classification, bilingual `English / Telugu` labels, `DOB`/`YOB`/12-digit ID/16-digit VID extraction, physical pixel-level preview redaction, and API/error/audit masking (`82` passing tests) |
