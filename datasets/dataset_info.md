# Dataset Information, Licences, and Usage Guidelines

> **Privacy & Compliance Notice**
> Never use real customer identity documents (passports, Aadhaar, PAN, driver's licences, or bank statements) in this project. All documents processed in demos and tests must come from public research datasets (used within their licence terms) or team-generated synthetic samples with fictional data.

---

## 1. FUNSD (Form Understanding in Noisy Scanned Documents)

- **Purpose in this project:** Evaluating document classification (`Form` category) and key-value field extraction on scanned form layouts.
- **Source:** Guillaume Jaume, Hazim Kemal Ekenel, and Jean-Philippe Thiran (2019), *FUNSD: A Dataset for Form Understanding in Noisy Scanned Documents*, ICDAR 2019 OST.
  Official page: https://guillaumejaume.github.io/FUNSD/
- **Licence & Usage Restrictions:**
  - Distributed for **non-commercial research and educational use** under the dataset's custom usage agreement (refer to the official FUNSD repository for the full terms).
  - **Redistribution policy:** We do **not** redistribute FUNSD files inside this repository (`datasets/funsd/` is git-ignored). Users who wish to run FUNSD benchmarks locally should download it directly from the official source.

---

## 2. SROIE (Scanned Receipts OCR and Information Extraction)

- **Purpose in this project:** Evaluating document classification (`Receipt` category) and structured text extraction (`Date`, `Address`, vendor/entity names) on scanned receipts.
- **Source:** ICDAR 2019 Competition on Scanned Receipts OCR and Information Extraction (Huang et al., 2019).
  Official competition page: https://rrc.cvc.uab.es/?ch=13
- **Licence & Usage Restrictions:**
  - Available for **academic and research purposes** via the ICDAR Robust Reading Competition portal (registration required on the portal).
  - **Redistribution policy:** We do **not** redistribute SROIE images or annotations inside this repository (`datasets/sroie/` is git-ignored). Users must obtain the dataset from the official ICDAR RRC site in accordance with its terms.

---

## 3. Team-Generated Synthetic KYC & ID-Card Samples

- **Purpose in this project:** Providing safe, realistic demo documents for all four categories (`Form`, `Receipt`, `ID-style card`, `Letter`), including noisy/skewed test cases and ground-truth JSON labels for measuring Field-level F1, straight-through processing rate, and CPU throughput.
- **Source:** Generated locally by our project script `datasets/generate_synthetic_data.py` (to be implemented in Phase 2/8) and stored in `datasets/sample/`.
- **Data Policy:**
  - 100% fictional names (e.g., *Aarav Sharma*, *Meera Nair*).
  - Fictional addresses and synthetic demo IDs (e.g., `KYC-104829`, `DEMO-992104`) that do not match real government ID formats or real people.
- **Licence:** Created by the project team; free to store and share within the project repository for hackathon and educational demos.
