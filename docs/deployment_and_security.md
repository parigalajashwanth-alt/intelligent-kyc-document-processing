# Security Audit & Deployment Readiness Checklist (Phase 8)

> **Important:** This system is a **hackathon / educational demonstration** using fictional synthetic data only. It is **not** ready for public internet deployment with real customer PII until the security gaps listed below are resolved.

---

## 1. Security Audit (What Is Verified vs. Remaining Gaps)

### Implemented & Tested Controls
1. **Sensitive ID Masking (`src/security/masking.py`):**
   - `mask_id_number()` hides leading characters (`KYC-104829` → `******4829`).
   - `sanitize_fields_for_persistence()` masks `id_number` values, normalized values, and ambiguous candidate lists before SQLite persistence and API responses.
   - `SensitiveDataFilter` scrubs recognizable ID patterns (`KYC-*`, `DEMO-*`) from Python logs.
2. **Upload & File Safety (`src/security/file_validator.py`):**
   - Validates extension allow-list (`jpg`, `jpeg`, `png`, `pdf`), max byte limit (`10 MB`), magic header bytes (`JPEG`, `PNG`, `PDF`), and declared MIME consistency.
   - Strips path traversal sequences (`sanitize_filename()`, `validate_safe_path()`) and cleans up temp files (`safe_temp_file()`).
   - Uploaded document images are **never** stored in SQLite.
3. **Database & Audit Integrity (`src/database/db.py`, `src/security/audit.py`):**
   - Parameterized SQL (`?` placeholders) used exclusively across all queries.
   - SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers prevent modifying or deleting `audit_logs`.
   - `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, and `PRAGMA journal_mode = WAL` enabled.

### Security Issues to Fix Before Any Public/Production Deployment
1. **No Authentication or RBAC:** FastAPI endpoints (`/process`, `/review-queue`, `/documents/{id}/review`, `/audit-logs`) currently accept unauthenticated requests and trust a self-reported `reviewer_id`. **Required fix:** Add OAuth2/OIDC or JWT authentication and role-based access control (`uploader`, `reviewer`, `auditor`).
2. **No Encryption at Rest:** Local SQLite (`data/kyc_records.db`) is unencrypted on disk. **Required fix:** Use encrypted cloud database storage (e.g., managed PostgreSQL with KMS encryption) or SQLCipher.
3. **No TLS / Rate Limiting:** Local `uvicorn` serves plain HTTP on `127.0.0.1:8000`. **Required fix:** Terminate HTTPS/TLS at a reverse proxy (Nginx/Caddy/Cloud Load Balancer) and add per-IP/user rate limiting on `/process`.
4. **In-Memory Preview Cache:** Streamlit caches uploaded image bytes in `st.session_state` for bounding-box display; multi-user deployments should enforce strict session timeouts and memory eviction.

---

## 2. Deployment Readiness Checklist (Not Deployed Yet)

| Area | Current Demo Setup | Production / Cloud Requirement |
| :--- | :--- | :--- |
| **Environment Config** | `.env.example` (`API_HOST`, `API_PORT`, `API_BASE_URL`, `DATABASE_PATH`, `CONFIDENCE_THRESHOLD`, `DEMO_ID_REGEX`) | Inject secrets & config via secret manager / container env vars; set `APP_ENV=production` |
| **System Binaries** | macOS Homebrew `tesseract 5.5.5` (`eng`) | Docker image must install `tesseract-ocr` + `tesseract-ocr-eng` (and `tesseract-ocr-tel` if needed) |
| **FastAPI Server** | `uvicorn app.main:app --host 127.0.0.1 --port 8000` | Run behind reverse proxy with `--workers` (with PostgreSQL) or Gunicorn + Uvicorn workers; bind `0.0.0.0` inside container |
| **Streamlit Frontend** | `streamlit run app/dashboard.py` (`localhost:8501`) | Run with `--server.headless true --server.enableCORS true` and point `API_BASE_URL` to internal backend service URL |
| **Persistent Storage** | Local SQLite file at `data/kyc_records.db` | Mount a persistent volume if using SQLite single-instance, or migrate `src/database/` to managed PostgreSQL for multi-worker scaling |
| **Reviewer Auth** | Free-text `reviewer_id` input in UI | Enforce SSO/JWT login and derive `actor_id` strictly from verified token claims |
