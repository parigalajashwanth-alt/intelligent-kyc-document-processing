# Security Audit & Deployment Guide (Phase 10A.1 Hardened)

> **Important:** This system is a **hackathon / educational demonstration** using fictional synthetic data only. It is **not** an official banking or government KYC verification service.

---

## 1. Access Control & Isolation Model

| Capability | Public Visitor (No Login) | Private Reviewer / Admin (Bearer Token) |
| :--- | :---: | :---: |
| `GET /health` | Allowed | Allowed |
| `GET /public/samples` (pre-generated fictional catalog) | Allowed | Allowed |
| `POST /public/process-sample` (isolated demo run, masked output, no DB write) | Allowed (Rate Limited) | Allowed |
| `POST /auth/login` (PBKDF2-SHA256 verification) | Allowed (Rate Limited) | Allowed |
| `POST /process` (arbitrary document upload -> SQLite) | **401 Unauthorized** | Allowed (Size & Rate Limited) |
| `GET /documents`, `GET /documents/{id}` | **401 Unauthorized** | Allowed |
| `GET /review-queue`, `POST /documents/{id}/review` | **401 Unauthorized** | Allowed (`actor_id` from token) |
| `GET /metrics`, `GET /audit-logs` | **401 Unauthorized** | Allowed |

### Key Hardening Controls Applied
1. **Isolated Public Demo (`GET /public/samples`, `POST /public/process-sample`):**
   - Public visitors cannot upload arbitrary files from the public internet or write records into reviewer SQLite tables (`persisted_to_reviewer_db=False`).
   - Requests are restricted to allow-listed filenames in `datasets/sample/ground_truth.json` and checked with `validate_safe_path()`.
2. **Interactive Password Hashing (`src/security/auth.py`):**
   - `python -m src.security.auth` uses `getpass.getpass()` hidden prompts (never CLI `--password` args, preventing shell-history leaks).
   - Uses `PBKDF2-HMAC-SHA256` (`310,000` iterations, 16-byte random salt, constant-time `hmac.compare_digest`), rejecting hashes below `100,000` iterations.
3. **Token & Session Hardening:**
   - Verifies decoded token header (`alg == "HS256"`, `typ == "KYC_SESSION"`), payload claims, `iat`, `exp`, HMAC signature, role (`reviewer`/`admin`), and bounded `revoked_jtis` logout table.
   - When `APP_ENV=production`, `SESSION_SECRET_KEY` must be at least `32` characters and user hashes must be configured; otherwise `/auth/login` fails closed (`503`).
4. **API & Header Hardening (`app/main.py`):**
   - Disables `/docs`, `/redoc`, and `/openapi.json` when `APP_ENV=production`.
   - Reads `UploadFile` in bounded 64 KB chunks (`413` immediately if exceeding `MAX_FILE_SIZE_MB`).
   - Adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on sensitive/auth endpoints.
   - Global exception handler returns `500 {"detail": "Internal server error."}` without exposing file paths or stack traces.
   - Strips wildcard `*` from `CORS_ALLOWED_ORIGINS` in production; when `TRUST_PROXY_HEADERS=true` behind a private/trusted proxy hop, resolves Render/Cloudflare's `True-Client-IP` / `CF-Connecting-IP` or the rightmost non-private `X-Forwarded-For` IP (never trusting forwarded headers when `TRUST_PROXY_HEADERS=false` or from direct public peers).

---

## 2. Environment Variables Reference

| Variable | Required in Prod | Default (Dev) | Purpose |
| :--- | :---: | :--- | :--- |
| `APP_ENV` | Yes | `development` | `production` disables `/docs` and enforces `>=32`-char secret |
| `PUBLIC_DEMO_MODE` | No | `true` | Enables public sample demo messaging |
| `API_BASE_URL` | Frontend | `http://127.0.0.1:8000` | FastAPI URL called by Streamlit (`st.secrets` or env) |
| `CORS_ALLOWED_ORIGINS` | Yes | `http://localhost:8501,http://127.0.0.1:8501` | Exact Streamlit frontend origin(s), comma-separated |
| `TRUST_PROXY_HEADERS` | On Render | `false` | Set `true` behind Render single-hop reverse proxy for rate limiting |
| `DATABASE_PATH` | Yes | `data/kyc_records.db` | SQLite path (use persistent mount e.g. `/var/data/kyc_records.db`) |
| `MAX_FILE_SIZE_MB` | No | `10` (`5` in `render.yaml`) | Max authorized upload size in MB |
| `PUBLIC_RATE_LIMIT_REQUESTS` | No | `20` | Max demo/upload requests per window per IP |
| `PUBLIC_RATE_LIMIT_WINDOW_SEC` | No | `60` | Sliding window duration in seconds |
| `LOGIN_RATE_LIMIT_REQUESTS` | No | `10` | Max `/auth/login` attempts per window per IP |
| `LOGIN_RATE_LIMIT_WINDOW_SEC` | No | `60` | Login rate-limit window in seconds |
| `SESSION_SECRET_KEY` | **Yes** | Ephemeral random (dev) | High-entropy secret (`>=32` chars) signing reviewer tokens |
| `SESSION_TTL_MINUTES` | No | `60` | Token expiration lifetime in minutes |
| `REVIEWER_USERNAME` | **Yes** | `""` | Reviewer login username |
| `REVIEWER_PASSWORD_HASH` | **Yes** | `""` | PBKDF2 hash from `python -m src.security.auth` |
| `ADMIN_USERNAME` | Optional | `""` | Optional admin login username |
| `ADMIN_PASSWORD_HASH` | Optional | `""` | Optional admin PBKDF2 hash |

---

## 3. Deployment Instructions (Not Deployed Yet)

### A. Backend — Render (`render.yaml` + `Dockerfile`)
1. Generate a reviewer password hash interactively (never use CLI flags or commit hashes):
   ```bash
   python -m src.security.auth
   ```
   *(Optional: run a second time if configuring `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH`.)*
2. Push your code to the `main` branch on GitHub (`git status` clean, no `.env`, `.db`, or `.streamlit/secrets.toml` tracked).
3. In Render, create a Blueprint (or Web Service) from your GitHub repo using `render.yaml` (`runtime: docker`, `plan: starter`, `healthCheckPath: /health`).
   - **Persistent Storage Requirement:** `render.yaml` mounts a 1 GB Render Persistent Disk at `/var/data` (`DATABASE_PATH=/var/data/kyc_records.db`, `--workers 1`). Render's Free web tier does **not** support persistent disks; without `plan: starter` (or external PostgreSQL), SQLite records and audit logs reset on restart.
4. Set the secret/un-synced environment variables in the Render Dashboard (`sync: false` in `render.yaml`):
   - `REVIEWER_USERNAME` (e.g., `reviewer_demo`)
   - `REVIEWER_PASSWORD_HASH` (the `pbkdf2_sha256$310000$...` string from step 1)
   - `CORS_ALLOWED_ORIGINS` (set temporarily to `http://localhost:8501` until step B gives you the live `https://<your-app>.streamlit.app` URL, then update it to that exact origin without any trailing slash or `*`)
   - Optional: `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `TRUSTED_PROXY_CIDRS`
   - `SESSION_SECRET_KEY` is auto-generated (`generateValue: true`, high-entropy >=32 chars) by `render.yaml`.
5. Wait for the Render deploy to become healthy and verify `GET https://<your-render-service>.onrender.com/health` returns `"status": "ok"`, `"tesseract_available": true`, and `"auth_configured": true` (while `/docs` returns `404` in production).

### B. Frontend — Streamlit Community Cloud (`.streamlit/config.toml`)
1. In Streamlit Community Cloud, create a new app connected to your GitHub repo (`main` branch, main file path `app/dashboard.py`).
2. Under **Advanced settings**, select **Python 3.13** (matching `requirements.txt`).
3. In **App Settings → Secrets**, add:
   ```toml
   API_BASE_URL = "https://your-fastapi-backend.onrender.com"
   ```
   Setting `API_BASE_URL` in Streamlit Secrets automatically locks the dashboard backend connection so public visitors cannot change it.
4. Copy the live Streamlit URL (e.g. `https://your-app.streamlit.app`), update `CORS_ALLOWED_ORIGINS` on Render to that exact origin, and re-check the Render backend.

### C. Pre-Showcase Verification Checklist
1. **Public Visitor Experience (Incognito / Other Device):** Confirm only `Public Synthetic Demo` and `Reviewer Login` appear, pre-generated fictional samples process with masked IDs (`******4829`), and unauthenticated API calls to `/documents` or `/review-queue` return `401`.
2. **Private Reviewer Experience:** Sign in via `Reviewer Login`, upload a synthetic document needing review, inspect bounding boxes in `Human Review Queue`, submit an approval/correction, verify `Audit History` logs the verified reviewer username with masked values, and verify `Sign Out` invalidates the session token immediately.

---

## 4. Honest Remaining Security Limitations

1. **No Database Encryption at Rest:** SQLite (`kyc_records.db`) stores masked values (`******4829`) and metadata unencrypted on disk. Production handling of real PII requires encrypted managed PostgreSQL (e.g., RDS/Cloud SQL with KMS).
2. **In-Memory Rate Limiter & Token Revocation:** `SlidingWindowRateLimiter` and `revoked_jtis` reside in single-process memory (`--workers 1`) and clear on server restart; multi-worker deployments require Redis + PostgreSQL.
3. **Proxy-Chain & Spoofing Uncertainty (Safe Fallback):**
   - While Render documentation notes Cloudflare-backed `CF-Connecting-IP` / `True-Client-IP` and `X-Forwarded-For: <client>, <cf_proxy>, <render_lb>`, we have not observed live header packets from a deployed Render container yet.
   - Public intermediate proxy hops (like Cloudflare's dynamic edge IPs) are not inside static RFC 1918 ranges unless explicitly listed in `TRUSTED_PROXY_CIDRS`; without `True-Client-IP`/`CF-Connecting-IP` or `TRUSTED_PROXY_CIDRS`, right-to-left parsing conservatively stops at the rightmost untrusted IP rather than trusting arbitrary leftmost entries.
   - **Recommended Safe Fallback:** If live Render verification shows unexpected or missing edge headers, set `TRUST_PROXY_HEADERS=false` to ignore all forwarded headers and rely on direct peer limiting + strict `MAX_FILE_SIZE_MB=5` + pre-generated sample isolation.
4. **Static Environment Accounts:** Reviewer/admin accounts come from environment variables without self-service password reset or MFA.
