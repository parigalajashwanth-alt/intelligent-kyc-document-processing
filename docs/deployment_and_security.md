# Security Audit & Deployment Guide (Phase 10A.1 Hardened)

> **Important:** This system is a **hackathon / educational demonstration** using fictional synthetic data only. It is **not** an official banking or government KYC verification service.

---

## 1. Access Control & Isolation Model

| Capability | Public Visitor (No Login) | Customer (`customer` Role) | Reviewer / Admin (`reviewer` / `admin`) |
| :--- | :---: | :---: | :---: |
| `GET /`, `/demo`, `/customer`, `/reviewer`, `GET /health` | Allowed | Allowed | Allowed |
| `GET /public/samples`, `/preview`, `/benchmarks` | Allowed | Allowed | Allowed |
| `POST /public/process-sample` (isolated demo, no DB write) | Allowed (Rate Limited) | Allowed | Allowed |
| `POST /auth/login`, `POST /auth/register` (customer only) | Allowed (Rate Limited) | Allowed | Allowed |
| `POST /process` (document upload -> SQLite) | **401 Unauthorized** | Allowed (`owner_username` bound) | Allowed (Size & Rate Limited) |
| `GET /documents`, `GET /documents/{id}` | **401 Unauthorized** | **Own records only** (`403` on others) | All records |
| `GET /customer/metrics` | **401 Unauthorized** | **Own metrics only** | Allowed |
| `GET /review-queue`, `POST /documents/{id}/review` | **401 Unauthorized** | **403 Forbidden** | Allowed (`actor_id` from token) |
| `GET /metrics`, `GET /admin/analytics`, `GET /audit-logs` | **401 Unauthorized** | **403 Forbidden** | Allowed |
| `GET/POST/PATCH /admin/users` | **401 Unauthorized** | **403 Forbidden** | **`admin` only** (`403` for `reviewer`) |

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
| `SESSION_SECRET_KEY` | **Yes** | Ephemeral random (dev) | High-entropy secret (`>=32` chars) signing portal tokens |
| `SESSION_TTL_MINUTES` | No | `60` | Token expiration lifetime in minutes |
| `CUSTOMER_USERNAME` | Optional | `""` | Demo customer login username (customers can also self-register) |
| `CUSTOMER_PASSWORD_HASH` | Optional | `""` | PBKDF2 hash from `python -m src.security.auth` |
| `REVIEWER_USERNAME` | **Yes** | `""` | Reviewer login username |
| `REVIEWER_PASSWORD_HASH` | **Yes** | `""` | PBKDF2 hash from `python -m src.security.auth` |
| `ADMIN_USERNAME` | Optional | `""` | Optional admin login username (unlocks `/admin/users`) |
| `ADMIN_PASSWORD_HASH` | Optional | `""` | Optional admin PBKDF2 hash |

---

## 3. Deployment Instructions (Free-Tier Docker Unified Service)

### Unified Fintech Web + FastAPI Service — Render Free Tier (`render.yaml` + `Dockerfile`)
1. Generate password hashes interactively (never use CLI flags or commit hashes):
   ```bash
   python -m src.security.auth
   ```
2. Push your code to the `main` branch on GitHub (`git status` clean, no `.env`, `.db`, or `.streamlit/secrets.toml` tracked).
3. In Render, create a Blueprint (or Docker Web Service) from your GitHub repo using `render.yaml` (`runtime: docker`, `plan: free`, `healthCheckPath: /health`).
   - **Free-Tier Storage Note:** `render.yaml` uses `plan: free` (zero cost) with `DATABASE_PATH=/tmp/kyc_records.db` (`--workers 1`), because Render Free services do not attach paid persistent disks (`starter` plan). Free-tier ephemeral SQLite resets on container spin-down/redeploy; upgrade to a Starter Persistent Disk (`/var/data/kyc_records.db`) or an external managed PostgreSQL database before storing persistent records.
4. Set the secret environment variables in the Render Dashboard (`sync: false` in `render.yaml`):
   - `CUSTOMER_USERNAME` & `CUSTOMER_PASSWORD_HASH`
   - `REVIEWER_USERNAME` & `REVIEWER_PASSWORD_HASH`
   - `ADMIN_USERNAME` & `ADMIN_PASSWORD_HASH`
   - `CORS_ALLOWED_ORIGINS` (exact deployed HTTPS origin, e.g. `https://intelligent-kyc-platform.onrender.com`, without trailing slash or `*`)
   - `SESSION_SECRET_KEY` is auto-generated (`generateValue: true`, `>=32` chars) by `render.yaml`.
5. Wait for the Render deploy to become healthy and verify `GET https://<your-service>.onrender.com/health` returns `"status": "ok"`, `"tesseract_available": true`, `"tel"` in `"available_languages"`, and `"auth_configured": true` (while `/docs` returns `404` in production).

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
