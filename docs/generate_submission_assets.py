"""Generate architecture diagram (PNG + SVG) and 10-slide hackathon deck (PPTX + PDF)."""

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

DOCS_DIR = Path(__file__).resolve().parent

NAVY = (15, 41, 74)
BLUE = (37, 99, 235)
TEAL = (20, 110, 100)
AMBER = (180, 105, 14)
SLATE = (71, 85, 105)
LIGHT_BG = (244, 246, 249)
WHITE = (255, 255, 255)
BORDER = (203, 213, 225)
TEXT_DARK = (22, 36, 59)


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load system TrueType font on macOS when available, falling back cleanly."""
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default(size=size)


def _draw_arrow(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[int, int]],
    color: tuple[int, int, int] = SLATE,
    width: int = 3,
    label: str | None = None,
    label_pos: tuple[int, int] | None = None,
) -> None:
    for p_start, p_end in zip(points[:-1], points[1:]):
        draw.line([p_start, p_end], fill=color, width=width)
    sx, sy = points[-2]
    ex, ey = points[-1]
    dx, dy = ex - sx, ey - sy
    length = max(1.0, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    head = 12
    p1 = (int(ex - head * ux + 6 * px), int(ey - head * uy + 6 * py))
    p2 = (int(ex - head * ux - 6 * px), int(ey - head * uy - 6 * py))
    draw.polygon([(ex, ey), p1, p2], fill=color)
    if label:
        lx, ly = label_pos if label_pos else ((sx + ex) // 2, (sy + ey) // 2 - 14)
        lfont = _font(14, bold=True)
        tb = draw.textbbox((lx, ly), label, font=lfont)
        draw.rounded_rectangle((tb[0] - 6, tb[1] - 3, tb[2] + 6, tb[3] + 3), radius=4, fill=WHITE, outline=color, width=1)
        draw.text((lx, ly), label, fill=color, font=lfont)


def _draw_box(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    title: str,
    subtitle: str,
    header_color: tuple[int, int, int] = NAVY,
    fill_color: tuple[int, int, int] = WHITE,
) -> None:
    x1, y1, x2, y2 = box
    draw.rounded_rectangle(box, radius=10, fill=fill_color, outline=header_color, width=3)
    draw.rounded_rectangle((x1, y1, x2, y1 + 38), radius=10, fill=header_color)
    draw.rectangle((x1, y1 + 22, x2, y1 + 38), fill=header_color)
    draw.text((x1 + 14, y1 + 9), title, fill=WHITE, font=_font(18, bold=True))
    y = y1 + 48
    for line in subtitle.splitlines():
        draw.text((x1 + 14, y), line, fill=TEXT_DARK, font=_font(15))
        y += 22


def generate_architecture_png_and_svg() -> tuple[Path, Path]:
    """Create docs/architecture.png and editable docs/architecture.svg."""
    w, h = 1800, 1020
    img = Image.new("RGB", (w, h), LIGHT_BG)
    draw = ImageDraw.Draw(img)

    # Header bar
    draw.rectangle((0, 0, w, 92), fill=NAVY)
    draw.text(
        (44, 20),
        "Intelligent KYC Document Processing — System Architecture",
        fill=WHITE,
        font=_font(30, bold=True),
    )
    draw.text(
        (44, 58),
        "Modular BFSI Pipeline: Upload -> Preprocessing -> Tesseract OCR -> Classification -> Extraction -> Validation -> Human Review -> SQLite Audit",
        fill=(210, 224, 240),
        font=_font(17),
    )

    # Tier containers
    draw.rounded_rectangle((36, 118, 430, 965), radius=14, fill=(235, 241, 248), outline=(180, 198, 220), width=2)
    draw.text((54, 134), "1. PRESENTATION TIER (UI)", fill=NAVY, font=_font(19, bold=True))

    draw.rounded_rectangle((468, 118, 860, 965), radius=14, fill=(235, 241, 248), outline=(180, 198, 220), width=2)
    draw.text((486, 134), "2. API GATEWAY TIER", fill=NAVY, font=_font(19, bold=True))

    draw.rounded_rectangle((898, 118, 1390, 965), radius=14, fill=(235, 241, 248), outline=(180, 198, 220), width=2)
    draw.text((916, 134), "3. CORE PROCESSING PIPELINE", fill=NAVY, font=_font(19, bold=True))

    draw.rounded_rectangle((1428, 118, 1764, 965), radius=14, fill=(235, 241, 248), outline=(180, 198, 220), width=2)
    draw.text((1446, 134), "4. SECURITY & SQLITE", fill=NAVY, font=_font(19, bold=True))

    # Boxes in Tier 1
    _draw_box(draw, (60, 185, 406, 330), "Document Upload & Preview", "JPG, JPEG, PNG, PDF\nSession-only preview + BBoxes\napp/dashboard.py", BLUE)
    _draw_box(draw, (60, 395, 406, 560), "Human Review Queue", "Inspect flagged fields & BBoxes\nApprove / Correct / Reject\napp/review.py", AMBER)
    _draw_box(draw, (60, 625, 406, 785), "KPIs & Audit History UI", "Live metrics & charts (/metrics)\nMasked audit trail (/audit-logs)\napp/dashboard.py", TEAL)
    _draw_box(draw, (60, 835, 406, 935), "HTTP API Client", "httpx REST calls only (no direct DB)\napp/api_client.py", NAVY)

    # Boxes in Tier 2
    _draw_box(draw, (492, 220, 836, 460), "FastAPI Backend Service", "app/main.py & app/schemas.py\nPOST /process\nGET /documents & /documents/{id}\nGET /review-queue\nPOST /documents/{id}/review\nGET /metrics, /audit-logs, /health", NAVY)
    _draw_box(draw, (492, 530, 836, 705), "Upload Security Gate", "src/security/file_validator.py\nMagic-byte MIME check\nExtension, size & path safety", BLUE)
    _draw_box(draw, (492, 760, 836, 920), "Central Config & Env", "src/config.py (.env.example)\nThreshold: 0.75 | Max: 10 MB\nConfigurable Demo ID Regex", SLATE)

    # Boxes in Tier 3
    _draw_box(draw, (922, 185, 1366, 320), "OpenCV Preprocessing", "src/ocr_engine/preprocessing.py\nBlur score, deskew, scale, CLAHE", BLUE)
    _draw_box(draw, (922, 355, 1366, 490), "Tesseract 5.5.5 OCR & PDF", "src/ocr_engine/ocr.py + pypdfium2\nReal words, bboxes & confidences", NAVY)
    _draw_box(draw, (922, 525, 1366, 650), "Rule-Based Classifier", "src/extraction/classifier.py\nForm, Receipt, ID-card, Letter", TEAL)
    _draw_box(draw, (922, 685, 1366, 810), "Structured Field Extractor", "src/extraction/field_extractor.py\nName, Date, ID, Address + ambiguity", TEAL)
    _draw_box(draw, (922, 840, 1366, 945), "Validation & Confidence Router", "src/validation/rules.py & confidence.py\nauto_approved | manual_review | rejected", AMBER)

    # Boxes in Tier 4
    _draw_box(draw, (1452, 200, 1740, 360), "ID Masking & Log Filter", "src/security/masking.py\nMasks IDs (******4829)\nScrubs logs & candidates", BLUE)
    _draw_box(draw, (1452, 415, 1740, 575), "Immutable Audit Trail", "src/security/audit.py\nAppend-only events\nMasked before/after values", AMBER)
    _draw_box(draw, (1452, 635, 1740, 895), "SQLite Database (WAL)", "src/database/db.py & models.py\n- documents\n- extracted_fields\n- audit_logs (no UPDATE/DELETE)\nNo raw images or raw IDs stored", NAVY)

    # Clean orthogonal connectors (zero box overlap)
    _draw_arrow(draw, [(406, 885), (448, 885), (448, 340), (492, 340)], NAVY, label="HTTP REST", label_pos=(405, 595))
    _draw_arrow(draw, [(664, 460), (664, 530)], BLUE)
    _draw_arrow(draw, [(836, 610), (878, 610), (878, 255), (922, 255)], BLUE, label="Verified", label_pos=(844, 425))
    _draw_arrow(draw, [(1144, 320), (1144, 355)], NAVY)
    _draw_arrow(draw, [(1144, 490), (1144, 525)], TEAL)
    _draw_arrow(draw, [(1144, 650), (1144, 685)], TEAL)
    _draw_arrow(draw, [(1144, 810), (1144, 840)], AMBER)
    _draw_arrow(draw, [(1366, 892), (1408, 892), (1408, 280), (1452, 280)], BLUE, label="Mask", label_pos=(1384, 580))
    _draw_arrow(draw, [(1596, 360), (1596, 415)], AMBER)
    _draw_arrow(draw, [(1596, 575), (1596, 635)], NAVY)
    _draw_arrow(
        draw,
        [(492, 415), (470, 415), (470, 992), (1596, 992), (1596, 895)],
        TEAL,
        label="Review / Metrics / Audit Queries",
        label_pos=(940, 982),
    )

    png_path = DOCS_DIR / "architecture.png"
    img.save(png_path, format="PNG")

    # Also save an editable SVG diagram source alongside architecture.mmd.
    svg_lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="420" viewBox="0 0 1200 420" font-family="Arial, sans-serif">',
        '  <rect width="1200" height="420" fill="#F4F6F9"/>',
        '  <rect width="1200" height="56" fill="#0F294A"/>',
        '  <text x="24" y="36" fill="#FFFFFF" font-size="20" font-weight="bold">Intelligent KYC Document Processing — Architecture Flow</text>',
        '  <g fill="#FFFFFF" stroke="#0F294A" stroke-width="2">',
        '    <rect x="24" y="95" width="190" height="90" rx="8"/>',
        '    <rect x="260" y="95" width="190" height="90" rx="8"/>',
        '    <rect x="496" y="95" width="210" height="90" rx="8"/>',
        '    <rect x="752" y="95" width="210" height="90" rx="8"/>',
        '    <rect x="1008" y="95" width="168" height="90" rx="8"/>',
        '    <rect x="260" y="250" width="210" height="95" rx="8"/>',
        '    <rect x="530" y="250" width="210" height="95" rx="8"/>',
        '    <rect x="800" y="250" width="210" height="95" rx="8"/>',
        '  </g>',
        '  <g fill="#16243B" font-size="13" font-weight="bold">',
        '    <text x="40" y="132">1. Streamlit Dashboard</text><text x="40" y="154" font-weight="normal">Upload + Preview + Review</text>',
        '    <text x="276" y="132">2. FastAPI Gateway</text><text x="276" y="154" font-weight="normal">HTTP + File Magic-Byte Check</text>',
        '    <text x="512" y="132">3. OpenCV + Tesseract 5.5.5</text><text x="512" y="154" font-weight="normal">Deskew, Blur, Words + BBoxes</text>',
        '    <text x="768" y="132">4. Classify &amp; Extract</text><text x="768" y="154" font-weight="normal">Form/Receipt/ID/Letter + Fields</text>',
        '    <text x="1022" y="132">5. Validate</text><text x="1022" y="154" font-weight="normal">Rules + 0.75 Conf.</text>',
        '    <text x="276" y="288">8. Human Review UI</text><text x="276" y="310" font-weight="normal">Approve / Correct / Reject</text>',
        '    <text x="546" y="288">7. SQLite (WAL) + Triggers</text><text x="546" y="310" font-weight="normal">Masked Fields + Audit Trail</text>',
        '    <text x="816" y="288">6. ID Masking &amp; Audit</text><text x="816" y="310" font-weight="normal">******4829 + No Raw IDs</text>',
        '  </g>',
        '  <g stroke="#2563EB" stroke-width="2.5">',
        '    <line x1="214" y1="140" x2="260" y2="140"/>',
        '    <line x1="450" y1="140" x2="496" y2="140"/>',
        '    <line x1="706" y1="140" x2="752" y2="140"/>',
        '    <line x1="962" y1="140" x2="1008" y2="140"/>',
        '    <line x1="1092" y1="185" x2="905" y2="250"/>',
        '    <line x1="800" y1="297" x2="740" y2="297"/>',
        '    <line x1="530" y1="297" x2="470" y2="297"/>',
        '    <line x1="355" y1="250" x2="355" y2="185"/>',
        '  </g>',
        '</svg>',
    ]
    svg_path = DOCS_DIR / "architecture.svg"
    svg_path.write_text("\n".join(svg_lines), encoding="utf-8")
    return png_path, svg_path


def _slides_spec() -> list[dict[str, Any]]:
    """Single source of truth for both PPTX and PDF 10-slide presentation."""
    return [
        {
            "title": "Intelligent KYC Document Processing",
            "subtitle": "Automated BFSI Document Reading, Extraction, Validation & Human-in-the-Loop Review",
            "bullets": [
                "Problem: Banks manually inspect thousands of KYC forms, ID cards, receipts, and letters—slow, costly, and error-prone.",
                "Goal: Automate document classification, field extraction, and rule checks while routing uncertain cases to human reviewers.",
                "Scope Notice: Hackathon demo system using 100% fictional synthetic documents (not official government KYC verification).",
            ],
            "kpis": [
                ("Dataset", "16 Synthetic Docs"),
                ("Field F1", "0.9725 (Synthetic)"),
                ("CPU Speed", "0.1665 s/page"),
                ("Tests Passing", "59 / 59"),
            ],
        },
        {
            "title": "Proposed Solution",
            "subtitle": "Modular Pipeline Combining Deterministic Validation with Human-in-the-Loop Control",
            "bullets": [
                "Multi-Format Ingestion: Accepts JPG, JPEG, PNG, and multi-page PDF with magic-byte MIME validation.",
                "OpenCV + Real OCR: Deskews tilted scans, checks blur/contrast, and extracts real Tesseract word bounding boxes & confidences.",
                "Explainable Extraction & Routing: Classifies 4 categories and extracts Name, Date, ID Number, and Address into structured JSON.",
                "Smart Routing: Auto-approves clean valid docs; routes missing, invalid, ambiguous, or <0.75 confidence fields to Human Review.",
                "Privacy-First Storage: Masks sensitive IDs (e.g., ******4829) in UI, logs, API responses, and immutable SQLite audit trails.",
            ],
        },
        {
            "title": "System Architecture",
            "subtitle": "Decoupled Streamlit UI -> FastAPI Gateway -> Processing Pipeline -> SQLite (WAL)",
            "image": str(DOCS_DIR / "architecture.png"),
            "bullets": [
                "Streamlit communicates strictly over HTTP with FastAPI (never accessing SQLite directly).",
                "Uploaded images stay in browser session memory for bounding-box preview and are never persisted in SQLite.",
            ],
        },
        {
            "title": "Technology Stack",
            "subtitle": "Lightweight, Python 3.13 & Apple Silicon Compatible CPU Stack",
            "table": {
                "headers": ["Layer", "Technology", "Role in Project"],
                "rows": [
                    ["Frontend UI", "Streamlit 1.68 + Pandas", "BFSI KPIs, upload preview, BBox review queue, audit view"],
                    ["Backend API", "FastAPI 0.165 + Pydantic + Uvicorn", "Typed REST endpoints, Swagger UI (/docs), error handling"],
                    ["Preprocessing", "OpenCV 5.1 + Pillow + pypdfium2", "Blur check, deskewing, scaling, CLAHE, PDF rasterization"],
                    ["OCR Engine", "Tesseract 5.5.5 + pytesseract", "Real word text, bounding boxes, and confidence scores"],
                    ["Storage & Audit", "SQLite (WAL) + Triggers", "Masked records, parameterized SQL, immutable audit logs"],
                ],
            },
        },
        {
            "title": "OCR Preprocessing & Document Classification",
            "subtitle": "OpenCV Enhancement + Transparent Rule-Based Categorization",
            "bullets": [
                "Preprocessing (src/ocr_engine/preprocessing.py): Laplacian blur scoring, +/-15 deg deskewing, adaptive upscaling, CLAHE contrast boost.",
                "OCR Output (src/ocr_engine/ocr.py): Preserves word-level bounding boxes aligned to preview coordinates and real Tesseract confidence [0.0-1.0].",
                "Classifier (src/extraction/classifier.py): Weighted keyword + layout rules classify Form, Receipt, ID-style card, Letter, or Unknown.",
                "Measured Classification Accuracy: 100.0% (16/16) across our synthetic evaluation set, with transparent reasoning & ambiguity flags.",
            ],
        },
        {
            "title": "Information Extraction & Validation Engine",
            "subtitle": "Structured JSON Extraction with Configurable BFSI Demo Rules",
            "bullets": [
                "Field Extraction: Regex + label variations + OCR span matching extract Name, Date, ID Number, and multi-line Address with real BBoxes.",
                "Receipt Safety: Explicitly excludes Receipt/Invoice/Bill/Order numbers so receipts are not confused with identity numbers.",
                "Ambiguity Detection: Multiple distinct candidates (e.g., two dates) are flagged as 'ambiguous' instead of silently guessing.",
                "Category-Specific Rules: Forms require all 4 fields; ID cards require Name/Date/ID; Receipts require Date/Address; Letters require Name/Date/Address.",
                "Routing Threshold: Default 0.75 OCR confidence threshold routes uncertain/invalid documents to 'manual_review' (never 'rejected' for low confidence).",
            ],
        },
        {
            "title": "Human Review Workflow & Security Controls",
            "subtitle": "Bounding-Box Verification, Masking, and Immutable Audit Trail",
            "bullets": [
                "Human Review Queue: Reviewers view flagged fields, error reasons, and color-coded bounding boxes on the document preview.",
                "Reviewer Decisions: Approve, Correct (re-validated against rules), or Reject via POST /documents/{id}/review.",
                "ID Masking & Log Scrubbing: Raw IDs (e.g., KYC-104829) are masked (******4829) before DB writes, API responses, and logs.",
                "Upload & SQL Security: Magic-byte MIME checks, path-traversal blocking, 0o600 temp-file cleanup, and parameterized SQL queries.",
                "Audit Immutability: SQLite BEFORE UPDATE / BEFORE DELETE triggers block any alteration of historical audit_logs.",
            ],
        },
        {
            "title": "Phase 8 Benchmark Results (Actual Measured Output)",
            "subtitle": "Evaluated on 16 Fictional Synthetic Documents (17 Pages) on Apple M2 CPU",
            "table": {
                "headers": ["Metric", "Baseline (No Adv. Prep.)", "Proposed System", "Target / Status"],
                "rows": [
                    ["Classification Accuracy", "100.0% (16/16)", "100.0% (16/16)", "Measured separately"],
                    ["Field Precision / Recall", "0.9815 / 0.9636", "0.9815 / 0.9636", "53 TP, 1 FP, 2 FN"],
                    ["Field-Level F1 Score", "0.9725", "0.9725", "Target >= 0.85 met (synthetic)"],
                    ["STP Rate (Valid Complete)", "83.33% (10/12)", "91.67% (11/12)", "+8.3% via deskew/enhance"],
                    ["Avg CPU Time / Page", "0.1575 s", "0.1665 s (max 0.2036 s)", "Target < 3.0 s/page met"],
                    ["CPU Throughput", "311.82 pages/min", "304.66 pages/min", "Tesseract OCR = 89% of time"],
                ],
            },
            "bullets": [
                "External Datasets (FUNSD & SROIE): Pending (not bundled due to external non-redistribution licences).",
            ],
        },
        {
            "title": "Limitations & Future Improvements",
            "subtitle": "Transparent Engineering Assessment & Production Roadmap",
            "bullets": [
                "Synthetic Scope: Current benchmarks measure 16 clean/distorted synthetic docs; real mobile photos, glare, and handwriting remain untested.",
                "Observed OCR Errors: Single-character confusion ('Deepa Iyer' -> 'Deepa lyer') and multi-date ambiguity (DOB + Issued On) rely on human review.",
                "Security Gaps Before Production: Requires OAuth2/JWT reviewer authentication, RBAC, TLS reverse proxy, and encrypted PostgreSQL storage.",
                "Future Enhancements: Benchmark on local FUNSD/SROIE downloads, add lightweight LayoutLM/DONUT fallback, and enable Telugu (tel) OCR pack.",
            ],
        },
        {
            "title": "Conclusion & Hackathon Demo Summary",
            "subtitle": "End-to-End Working MVP — Ready for Live Demonstration",
            "bullets": [
                "Complete 9-Phase Modular Build: OpenCV + Tesseract 5.5.5 + FastAPI + Streamlit + SQLite with 59/59 passing automated tests.",
                "Fast & Explainable: ~0.17 s/page CPU speed (~305 pages/min) with real OCR confidence scores and transparent validation rules.",
                "Privacy & Governance Ready for Demo: Masked IDs, magic-byte upload checks, and SQLite trigger-protected audit logs.",
                "GitHub Repo: https://github.com/parigalajashwanth-alt/intelligent-kyc-document-processing",
                "Demo Guide: See docs/demo_guide.md for the 2-terminal startup commands and 4-minute walkthrough.",
            ],
        },
    ]


def generate_pptx(slides: list[dict[str, Any]]) -> Path:
    """Create editable 16:9 PowerPoint presentation at docs/presentation.pptx."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    navy_rgb = RGBColor(*NAVY)
    blue_rgb = RGBColor(*BLUE)
    bg_rgb = RGBColor(*LIGHT_BG)
    white_rgb = RGBColor(*WHITE)
    dark_rgb = RGBColor(*TEXT_DARK)
    slate_rgb = RGBColor(*SLATE)

    for idx, spec in enumerate(slides, start=1):
        slide = prs.slides.add_slide(blank_layout)

        # Light grey background
        bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5))
        bg.fill.solid()
        bg.fill.fore_color.rgb = bg_rgb
        bg.line.fill.background()

        # Navy header bar
        hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.25))
        hdr.fill.solid()
        hdr.fill.fore_color.rgb = navy_rgb
        hdr.line.fill.background()

        # Accent bar
        acc = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.25), Inches(13.333), Inches(0.06))
        acc.fill.solid()
        acc.fill.fore_color.rgb = blue_rgb
        acc.line.fill.background()

        title_box = slide.shapes.add_textbox(Inches(0.6), Inches(0.18), Inches(11.5), Inches(0.6))
        tf = title_box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = spec["title"]
        p.font.size = Pt(28)
        p.font.bold = True
        p.font.color.rgb = white_rgb

        sub_box = slide.shapes.add_textbox(Inches(0.6), Inches(0.75), Inches(11.8), Inches(0.4))
        stf = sub_box.text_frame
        stf.word_wrap = True
        sp = stf.paragraphs[0]
        sp.text = spec["subtitle"]
        sp.font.size = Pt(14)
        sp.font.color.rgb = RGBColor(210, 224, 240)

        top_cursor = 1.6

        if "kpis" in spec:
            kpis = spec["kpis"]
            card_w = 2.85
            gap = 0.25
            start_x = 0.6
            for k_idx, (k_label, k_val) in enumerate(kpis):
                cx = start_x + k_idx * (card_w + gap)
                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx), Inches(top_cursor), Inches(card_w), Inches(1.15))
                card.fill.solid()
                card.fill.fore_color.rgb = white_rgb
                card.line.color.rgb = RGBColor(*BORDER)

                ktf = slide.shapes.add_textbox(Inches(cx + 0.18), Inches(top_cursor + 0.14), Inches(card_w - 0.3), Inches(0.9)).text_frame
                ktf.word_wrap = True
                kp1 = ktf.paragraphs[0]
                kp1.text = k_label.upper()
                kp1.font.size = Pt(11)
                kp1.font.bold = True
                kp1.font.color.rgb = slate_rgb
                kp2 = ktf.add_paragraph()
                kp2.text = k_val
                kp2.font.size = Pt(20)
                kp2.font.bold = True
                kp2.font.color.rgb = navy_rgb
            top_cursor += 1.45

        if "image" in spec and Path(spec["image"]).is_file():
            slide.shapes.add_picture(spec["image"], Inches(1.1), Inches(top_cursor), width=Inches(11.1), height=Inches(4.35))
            top_cursor += 4.45

        if "table" in spec:
            tbl_data = spec["table"]
            rows_cnt = 1 + len(tbl_data["rows"])
            cols_cnt = len(tbl_data["headers"])
            tbl_h = min(3.8, 0.52 * rows_cnt)
            table_shape = slide.shapes.add_table(rows_cnt, cols_cnt, Inches(0.6), Inches(top_cursor), Inches(12.1), Inches(tbl_h))
            table = table_shape.table
            for c_idx, h_text in enumerate(tbl_data["headers"]):
                cell = table.cell(0, c_idx)
                cell.fill.solid()
                cell.fill.fore_color.rgb = navy_rgb
                p = cell.text_frame.paragraphs[0]
                p.text = h_text
                p.font.size = Pt(13)
                p.font.bold = True
                p.font.color.rgb = white_rgb
            for r_idx, row_vals in enumerate(tbl_data["rows"], start=1):
                for c_idx, val in enumerate(row_vals):
                    cell = table.cell(r_idx, c_idx)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = white_rgb if r_idx % 2 == 1 else RGBColor(238, 242, 247)
                    p = cell.text_frame.paragraphs[0]
                    p.text = val
                    p.font.size = Pt(12)
                    p.font.color.rgb = dark_rgb
            top_cursor += tbl_h + 0.25

        if "bullets" in spec:
            bullets_box = slide.shapes.add_textbox(Inches(0.65), Inches(top_cursor), Inches(12.0), Inches(7.0 - top_cursor))
            btf = bullets_box.text_frame
            btf.word_wrap = True
            for b_idx, bullet in enumerate(spec["bullets"]):
                bp = btf.paragraphs[0] if b_idx == 0 else btf.add_paragraph()
                bp.text = f"•  {bullet}"
                bp.font.size = Pt(16 if "image" not in spec else 14)
                bp.font.color.rgb = dark_rgb
                bp.space_after = Pt(10)

        # Footer
        ftr = slide.shapes.add_textbox(Inches(0.6), Inches(7.08), Inches(12.1), Inches(0.32))
        fp = ftr.text_frame.paragraphs[0]
        fp.text = f"Intelligent KYC Document Processing (BFSI Hackathon Demo)   |   Slide {idx} of {len(slides)}"
        fp.alignment = PP_ALIGN.RIGHT
        fp.font.size = Pt(10)
        fp.font.color.rgb = slate_rgb

    out_path = DOCS_DIR / "presentation.pptx"
    prs.save(out_path)
    return out_path


def _wrap_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int
) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def generate_pdf_deck(slides: list[dict[str, Any]]) -> Path:
    """Render matching 10-slide 16:9 PDF deck at docs/presentation.pdf."""
    w, h = 1600, 900
    pages: list[Image.Image] = []

    for idx, spec in enumerate(slides, start=1):
        img = Image.new("RGB", (w, h), LIGHT_BG)
        draw = ImageDraw.Draw(img)

        draw.rectangle((0, 0, w, 138), fill=NAVY)
        draw.rectangle((0, 138, w, 146), fill=BLUE)
        draw.text((64, 24), spec["title"], fill=WHITE, font=_font(36, bold=True))
        draw.text((64, 82), spec["subtitle"], fill=(210, 224, 240), font=_font(20))

        y = 180

        if "kpis" in spec:
            card_w = 340
            gap = 36
            start_x = 64
            for k_idx, (k_label, k_val) in enumerate(spec["kpis"]):
                cx = start_x + k_idx * (card_w + gap)
                draw.rounded_rectangle((cx, y, cx + card_w, y + 124), radius=10, fill=WHITE, outline=BORDER, width=2)
                draw.rectangle((cx, y, cx + card_w, y + 6), fill=NAVY)
                draw.text((cx + 22, y + 22), k_label.upper(), fill=SLATE, font=_font(16, bold=True))
                draw.text((cx + 22, y + 58), k_val, fill=NAVY, font=_font(28, bold=True))
            y += 160

        if "image" in spec and Path(spec["image"]).is_file():
            arch = Image.open(spec["image"]).convert("RGB")
            target_w = 1220
            target_h = int(arch.height * (target_w / arch.width))
            if target_h > 500:
                target_h = 500
                target_w = int(arch.width * (target_h / arch.height))
            arch_resized = arch.resize((target_w, target_h), Image.Resampling.LANCZOS)
            img.paste(arch_resized, ((w - target_w) // 2, y))
            y += target_h + 24

        if "table" in spec:
            tbl = spec["table"]
            cols = len(tbl["headers"])
            col_w = (w - 128) // cols
            row_h = 52
            x0 = 64
            for c_idx, h_text in enumerate(tbl["headers"]):
                rx1 = x0 + c_idx * col_w
                draw.rectangle((rx1, y, rx1 + col_w, y + row_h), fill=NAVY, outline=BORDER)
                draw.text((rx1 + 14, y + 15), h_text, fill=WHITE, font=_font(18, bold=True))
            y += row_h
            for r_idx, row_vals in enumerate(tbl["rows"]):
                bg = WHITE if r_idx % 2 == 0 else (238, 242, 247)
                for c_idx, val in enumerate(row_vals):
                    rx1 = x0 + c_idx * col_w
                    draw.rectangle((rx1, y, rx1 + col_w, y + row_h), fill=bg, outline=BORDER)
                    draw.text((rx1 + 14, y + 15), val, fill=TEXT_DARK, font=_font(16))
                y += row_h
            y += 28

        if "bullets" in spec:
            b_font = _font(22 if "image" not in spec else 19)
            for bullet in spec["bullets"]:
                wrapped = _wrap_text(draw, bullet, b_font, w - 180)
                for line_idx, line in enumerate(wrapped):
                    prefix = "•  " if line_idx == 0 else "   "
                    draw.text((72, y), f"{prefix}{line}", fill=TEXT_DARK, font=b_font)
                    y += 34
                y += 14

        draw.line([(64, h - 52), (w - 64, h - 52)], fill=BORDER, width=2)
        footer = f"Intelligent KYC Document Processing (BFSI Hackathon Demo)   |   Slide {idx} of {len(slides)}"
        draw.text((w - 680, h - 38), footer, fill=SLATE, font=_font(15))
        pages.append(img)

    out_pdf = DOCS_DIR / "presentation.pdf"
    pages[0].save(
        out_pdf,
        format="PDF",
        save_all=True,
        append_images=pages[1:],
        resolution=150.0,
    )
    return out_pdf


def main() -> None:
    png_path, svg_path = generate_architecture_png_and_svg()
    slides = _slides_spec()
    pptx_path = generate_pptx(slides)
    pdf_path = generate_pdf_deck(slides)
    print(f"Generated: {png_path}")
    print(f"Generated: {svg_path}")
    print(f"Generated: {pptx_path}")
    print(f"Generated: {pdf_path}")


if __name__ == "__main__":
    main()
