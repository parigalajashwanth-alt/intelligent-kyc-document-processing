# Final Demo Guide — Intelligent KYC Document Processing

> **Demo Disclaimer:** This is a hackathon prototype using **100% fictional synthetic documents**. It does not connect to government identity databases or provide official banking KYC approval.

---

## 1. Installation & Setup (macOS Apple Silicon)

1. **Install Tesseract OCR (if not already installed):**
   ```bash
   brew install tesseract
   ```
2. **Navigate to the project directory and activate the virtual environment:**
   ```bash
   cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
   source .venv/bin/activate
   ```
3. **Verify environment configuration:**
   - Default configuration works out of the box. To customize ports, thresholds, or regex rules, copy `.env.example` to `.env`:
     ```bash
     cp .env.example .env
     ```
4. **Verify all 59 automated tests pass before the demo:**
   ```bash
   pytest -v
   ```

---

## 2. Starting the Application (2 Terminals)

### Terminal 1 — Start FastAPI Backend
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
- Swagger API docs: `http://127.0.0.1:8000/docs`
- Health endpoint: `http://127.0.0.1:8000/health`

### Terminal 2 — Start Streamlit BFSI Dashboard
```bash
cd /Users/jashwanthparigala/.gemini/antigravity/scratch/intelligent-kyc-processing
source .venv/bin/activate
streamlit run app/dashboard.py
```

---

## 3. Opening & Using the Dashboard

Open **`http://localhost:8501`** in your browser. Confirm the sidebar badge shows **`Backend: OK | OCR: tesseract`**.

### Step A — Upload & Process a Synthetic Document
1. Select **Upload & Process** in the left sidebar.
2. Upload any file from `datasets/sample/` (or pick one in **"Or Test With Included Synthetic Samples"**):
   - Try **`sample_form.png`** → automatically classified as `form`, extracts `Aarav Sharma`, `2026-12-08`, masked ID `******4829`, and `42 MG Road, Bengaluru 560001` → status **`Auto-Approved`**.
   - Notice the left panel shows the document with **green bounding boxes** around each extracted field.
3. Now process **`form_missing_id.png`** or **`id_card_invalid_id.png`** → status **`Needs Human Review`**.

### Step B — Review, Correct, Approve, or Reject in the Human Review Queue
1. Select **Human Review Queue** in the sidebar.
2. Pick the flagged document from the dropdown.
3. Inspect the highlighted bounding boxes (amber/red for flagged fields) and validation errors.
4. Under **Submit Reviewer Decision**:
   - **Correct:** Select `id_number`, choose `corrected`, enter a valid fictional ID such as `DEMO-998877`, enter a Reviewer ID (`demo_reviewer_01`), and click **Submit Decision**. Notice the API returns **`*******8877`** (masked!) and moves the document to `reviewed_approved`.
   - **Approve:** Select any low-confidence legible field, choose `approved`, and submit.
   - **Reject:** Upload `receipt_missing_date.png`, open it in the queue, choose `rejected` on `date` with a note, and submit to move it to `rejected`.

### Step C — View KPI Metrics & Immutable Audit History
1. Open **Overview & Metrics** to show updated KPI cards (`Total Documents`, `Successfully Processed`, `Pending Human Review`, `Rejected Documents`), real CPU timings (`~0.17 s/page`), and status/category charts.
2. Open **Audit History** to show the immutable event log (`DOCUMENT_PROCESSED`, `REVIEW_CORRECTED`, `REVIEW_APPROVED`, `REVIEW_REJECTED`) with **masked before/after values** and reviewer IDs.

---

## 4. Suggested 3–5 Minute Hackathon Demo Sequence

- **0:00 – 0:45 (Problem & Solution):** Introduce manual KYC bottlenecks in BFSI and show the architecture diagram (`docs/architecture.png`). Emphasize synthetic data + human-in-the-loop safety.
- **0:45 – 1:45 (Automated Straight-Through Processing):** On **Upload & Process**, run `sample_form.png` and `form_multipage.pdf`. Point out real Tesseract confidence scores, bounding boxes, masked ID (`******4829`), and sub-second CPU timing.
- **1:45 – 3:00 (Exception Handling & Human Review):** Run `id_card_invalid_id.png`, switch to **Human Review Queue**, show the highlighted flagged box, correct the ID to `DEMO-998877`, and show immediate masking (`*******8877`) + status update.
- **3:00 – 3:45 (Governance & Auditability):** Open **Audit History** and **Overview & Metrics** to show the immutable SQLite audit trail and live KPIs.
- **3:45 – 4:30 (Benchmarks & Limitations):** Share measured Phase 8 metrics (`100%` classification accuracy, `0.9725` field F1 on our 16-doc synthetic benchmark, `0.1665 s/page` CPU, `91.67%` STP on complete docs) and honestly note limitations (synthetic scope, FUNSD/SROIE pending, pre-production auth/TLS requirements).
