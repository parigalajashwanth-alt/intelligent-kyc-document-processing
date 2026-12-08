"""Generate 100% fictional synthetic KYC sample documents for testing and benchmarking."""

from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.config import PROJECT_ROOT


@dataclass(frozen=True)
class SyntheticSampleSpec:
    """Definition of one fictional synthetic KYC document."""

    filename: str
    document_type: str
    title: str
    pages_lines: list[list[str]]
    size: tuple[int, int]
    expected_fields: dict[str, str | None]
    expected_status: str
    accent_color: tuple[int, int, int]
    file_format: str = "PNG"  # "PNG", "JPEG", or "PDF"
    skew_deg: float = 0.0
    blur_radius: float = 0.0
    low_contrast: bool = False
    quality_tag: str = "clean"


SYNTHETIC_SAMPLES: list[SyntheticSampleSpec] = [
    # --- 1-4: Core baseline samples (kept compatible with Phase 3-7 tests) ---
    SyntheticSampleSpec(
        filename="sample_form.png",
        document_type="form",
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        pages_lines=[
            [
                "Application Number: APP-881204",
                "Full Name: Aarav Sharma",
                "Date: 2026-12-08",
                "ID Number: KYC-104829",
                "Address: 42 MG Road,",
                "Bengaluru 560001",
                "Declaration: Demo synthetic form for testing only.",
                "Signature: Aarav Sharma",
            ]
        ],
        size=(1100, 760),
        expected_fields={
            "name": "Aarav Sharma",
            "date": "2026-12-08",
            "id_number": "KYC-104829",
            "address": "42 MG Road, Bengaluru 560001",
        },
        expected_status="auto_approved",
        accent_color=(20, 52, 102),
        quality_tag="clean",
    ),
    SyntheticSampleSpec(
        filename="sample_receipt.png",
        document_type="receipt",
        title="GREENLEAF DEMO MART - PAYMENT RECEIPT",
        pages_lines=[
            [
                "Receipt No: RCP-90124",
                "Invoice Date: 15-08-2025",
                "Customer Name: Meera Nair",
                "Address: 18 Park Street, Pune 411001",
                "Item: Office Supplies   Qty: 2   150.00",
                "Subtotal: 300.00",
                "Tax (GST 6%): 18.00",
                "Grand Total: 318.00",
                "Payment Method: Demo Card - Thank you for shopping",
            ]
        ],
        size=(1050, 760),
        expected_fields={
            "name": "Meera Nair",
            "date": "15-08-2025",
            "id_number": None,
            "address": "18 Park Street, Pune 411001",
        },
        expected_status="auto_approved",
        accent_color=(30, 86, 65),
        quality_tag="clean",
    ),
    SyntheticSampleSpec(
        filename="sample_id_card.png",
        document_type="id_card",
        title="FICTIONAL REPUBLIC - DEMO IDENTITY CARD",
        pages_lines=[
            [
                "Demo ID: DEMO-552190",
                "Cardholder Name: Kiran Rao",
                "Date of Birth: 14/05/1992",
                "Address: 74 Lake View Colony, Kurnool 518001",
                "Valid Thru: 14/05/2030",
            ]
        ],
        size=(1050, 560),
        expected_fields={
            "name": "Kiran Rao",
            "date": "14/05/1992",
            "id_number": "DEMO-552190",
            "address": "74 Lake View Colony, Kurnool 518001",
        },
        expected_status="auto_approved",
        accent_color=(15, 45, 90),
        quality_tag="clean",
    ),
    SyntheticSampleSpec(
        filename="sample_letter.png",
        document_type="letter",
        title="HORIZON DEMO BANK - OFFICIAL LETTER",
        pages_lines=[
            [
                "Subject: KYC Address Confirmation Notice",
                "Date: 08 Dec 2026",
                "Dear Rohan Verma,",
                "We hereby confirm that your fictional demo profile has been updated.",
                "Please review the enclosed summary for your records and future reference.",
                "ID Number: KYC-778210",
                "Address: 109 Cedar Avenue, Hyderabad 500081",
                "Yours sincerely,",
                "Demo Customer Operations Team",
            ]
        ],
        size=(1150, 820),
        expected_fields={
            "name": "Rohan Verma",
            "date": "08 Dec 2026",
            "id_number": "KYC-778210",
            "address": "109 Cedar Avenue, Hyderabad 500081",
        },
        expected_status="auto_approved",
        accent_color=(45, 65, 95),
        quality_tag="clean",
    ),
    # --- 5-8: Additional Forms (JPEG, skewed, missing field, multi-page PDF) ---
    SyntheticSampleSpec(
        filename="form_varied_labels.jpg",
        document_type="form",
        title="SUMMIT DEMO FINANCE - REGISTRATION FORM",
        pages_lines=[
            [
                "Application Number: APP-993012",
                "Applicant Name - Divya Krishnan",
                "DOB: 22-03-1991",
                "Identity No: DEMO-441920",
                "Residential Address: 55 Harbour View Lane, Kochi 682001",
                "Declaration: Fictional applicant data for hackathon evaluation.",
                "Signature: Divya Krishnan",
            ]
        ],
        size=(1120, 720),
        expected_fields={
            "name": "Divya Krishnan",
            "date": "22-03-1991",
            "id_number": "DEMO-441920",
            "address": "55 Harbour View Lane, Kochi 682001",
        },
        expected_status="auto_approved",
        accent_color=(24, 62, 112),
        file_format="JPEG",
        quality_tag="jpeg_varied_labels",
    ),
    SyntheticSampleSpec(
        filename="form_skewed.png",
        document_type="form",
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        pages_lines=[
            [
                "Application Number: APP-512098",
                "Full Name: Siddharth Menon",
                "Date: 2026-11-19",
                "ID Number: KYC-663210",
                "Address: 88 Temple Street, Mysuru 570001",
                "Declaration: Synthetic tilted scan for deskew benchmark.",
                "Signature: Siddharth Menon",
            ]
        ],
        size=(1120, 740),
        expected_fields={
            "name": "Siddharth Menon",
            "date": "2026-11-19",
            "id_number": "KYC-663210",
            "address": "88 Temple Street, Mysuru 570001",
        },
        expected_status="auto_approved",
        accent_color=(20, 52, 102),
        skew_deg=3.5,
        quality_tag="skewed",
    ),
    SyntheticSampleSpec(
        filename="form_missing_id.png",
        document_type="form",
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        pages_lines=[
            [
                "Application Number: APP-774501",
                "Full Name: Anjali Deshmukh",
                "Date: 2026-12-01",
                "Address: 14 Station Road, Nagpur 440001",
                "Declaration: Missing ID number should trigger human review.",
                "Signature: Anjali Deshmukh",
            ]
        ],
        size=(1100, 700),
        expected_fields={
            "name": "Anjali Deshmukh",
            "date": "2026-12-01",
            "id_number": None,
            "address": "14 Station Road, Nagpur 440001",
        },
        expected_status="manual_review",
        accent_color=(20, 52, 102),
        quality_tag="missing_fields",
    ),
    SyntheticSampleSpec(
        filename="form_multipage.pdf",
        document_type="form",
        title="HORIZON DEMO BANK - MULTI-PAGE KYC FORM",
        pages_lines=[
            [
                "Application Number: APP-330911",
                "Full Name: Vikramaditya Joshi",
                "ID Number: KYC-884120",
                "Account Type: Demo Savings",
            ],
            [
                "Application Form Continuation - Page 2",
                "Date: 2026-12-05",
                "Address: 27 Banyan Avenue, Jaipur 302001",
                "Signature: Vikramaditya Joshi",
            ],
        ],
        size=(1100, 680),
        expected_fields={
            "name": "Vikramaditya Joshi",
            "date": "2026-12-05",
            "id_number": "KYC-884120",
            "address": "27 Banyan Avenue, Jaipur 302001",
        },
        expected_status="auto_approved",
        accent_color=(20, 52, 102),
        file_format="PDF",
        quality_tag="multipage_pdf",
    ),
    # --- 9-11: Additional Receipts ---
    SyntheticSampleSpec(
        filename="receipt_no_name.jpg",
        document_type="receipt",
        title="METRO DEMO PHARMACY - TAX INVOICE RECEIPT",
        pages_lines=[
            [
                "Bill No: INV-44102",
                "Receipt Date: 12/10/2025",
                "Address: 301 Market Road, Surat 395003",
                "Item: First Aid Kit   Qty: 1   240.00",
                "Subtotal: 240.00",
                "Tax: 12.00",
                "Grand Total: 252.00",
                "Thank you for your purchase",
            ]
        ],
        size=(1060, 720),
        expected_fields={
            "name": None,
            "date": "12/10/2025",
            "id_number": None,
            "address": "301 Market Road, Surat 395003",
        },
        expected_status="auto_approved",
        accent_color=(30, 86, 65),
        file_format="JPEG",
        quality_tag="jpeg_optional_missing",
    ),
    SyntheticSampleSpec(
        filename="receipt_low_contrast.png",
        document_type="receipt",
        title="SUNRISE DEMO BOOKSTORE - RECEIPT",
        pages_lines=[
            [
                "Receipt No: RCP-55019",
                "Date: 19-09-2025",
                "Customer Name: Tarun Bhatia",
                "Address: 62 College Road, Nashik 422005",
                "Item: Python Guide   Qty: 1   450.00",
                "Subtotal: 450.00",
                "Tax: 22.50",
                "Total Amount: 472.50",
            ]
        ],
        size=(1060, 720),
        expected_fields={
            "name": "Tarun Bhatia",
            "date": "19-09-2025",
            "id_number": None,
            "address": "62 College Road, Nashik 422005",
        },
        expected_status="auto_approved",
        accent_color=(60, 95, 80),
        low_contrast=True,
        quality_tag="low_contrast",
    ),
    SyntheticSampleSpec(
        filename="receipt_missing_date.png",
        document_type="receipt",
        title="CITY DEMO SERVICES - PAYMENT RECEIPT",
        pages_lines=[
            [
                "Receipt No: RCP-61209",
                "Customer Name: Pooja Kulkarni",
                "Address: 11 River Road, Vadodara 390001",
                "Item: Courier Fee   Qty: 1   95.00",
                "Subtotal: 95.00",
                "Tax: 5.00",
                "Grand Total: 100.00",
            ]
        ],
        size=(1050, 680),
        expected_fields={
            "name": "Pooja Kulkarni",
            "date": None,
            "id_number": None,
            "address": "11 River Road, Vadodara 390001",
        },
        expected_status="manual_review",
        accent_color=(30, 86, 65),
        quality_tag="missing_fields",
    ),
    # --- 12-14: Additional ID-style cards ---
    SyntheticSampleSpec(
        filename="id_card_compact.jpg",
        document_type="id_card",
        title="DEMO CITIZEN IDENTITY CARD",
        pages_lines=[
            [
                "Card No: DEMO-319044",
                "Holder Name: Nisha Kapoor",
                "DOB: 09/07/1996",
                "Issued On: 01/01/2024",
                "Valid Thru: 01/01/2034",
            ]
        ],
        size=(760, 460),
        expected_fields={
            "name": "Nisha Kapoor",
            "date": "09/07/1996",
            "id_number": "DEMO-319044",
            "address": None,
        },
        expected_status="auto_approved",
        accent_color=(15, 45, 90),
        file_format="JPEG",
        quality_tag="compact_jpeg",
    ),
    SyntheticSampleSpec(
        filename="id_card_skewed_blur.png",
        document_type="id_card",
        title="FICTIONAL STATE - DEMO ID CARD",
        pages_lines=[
            [
                "Demo ID: KYC-910244",
                "Cardholder Name: Arjun Malhotra",
                "Date of Birth: 18-02-1990",
                "Address: 21 Hilltop Colony, Shimla 171001",
                "Valid Thru: 18-02-2031",
            ]
        ],
        size=(1060, 560),
        expected_fields={
            "name": "Arjun Malhotra",
            "date": "18-02-1990",
            "id_number": "KYC-910244",
            "address": "21 Hilltop Colony, Shimla 171001",
        },
        expected_status="auto_approved",
        accent_color=(15, 45, 90),
        skew_deg=-3.0,
        blur_radius=1.0,
        quality_tag="skewed_blurry",
    ),
    SyntheticSampleSpec(
        filename="id_card_invalid_id.png",
        document_type="id_card",
        title="FICTIONAL REPUBLIC - DEMO IDENTITY CARD",
        pages_lines=[
            [
                "Demo ID: 99-BAD",
                "Cardholder Name: Deepa Iyer",
                "Date of Birth: 11/11/1993",
                "Address: 40 Beach Road, Chennai 600001",
                "Valid Thru: 11/11/2032",
            ]
        ],
        size=(1050, 560),
        expected_fields={
            "name": "Deepa Iyer",
            "date": "11/11/1993",
            "id_number": "99-BAD",
            "address": "40 Beach Road, Chennai 600001",
        },
        expected_status="manual_review",
        accent_color=(15, 45, 90),
        quality_tag="invalid_id",
    ),
    # --- 15-16: Additional Letters ---
    SyntheticSampleSpec(
        filename="letter_signature_fallback.png",
        document_type="letter",
        title="CUSTOMER CONFIRMATION LETTER",
        pages_lines=[
            [
                "Subject: Demo Account Verification Request",
                "Date: 10 Nov 2026",
                "Dear Sir/Madam,",
                "Please find enclosed my fictional details for the hackathon demo workflow.",
                "I hereby confirm that the address and synthetic ID listed below are accurate.",
                "KYC ID: KYC-225588",
                "Address: 77 Elm Street, Lucknow 226001",
                "Yours sincerely,",
                "Sneha Kulkarni",
            ]
        ],
        size=(1150, 820),
        expected_fields={
            "name": "Sneha Kulkarni",
            "date": "10 Nov 2026",
            "id_number": "KYC-225588",
            "address": "77 Elm Street, Lucknow 226001",
        },
        expected_status="auto_approved",
        accent_color=(45, 65, 95),
        quality_tag="signature_fallback",
    ),
    SyntheticSampleSpec(
        filename="letter_missing_address.pdf",
        document_type="letter",
        title="HORIZON DEMO BANK - OFFICIAL LETTER",
        pages_lines=[
            [
                "Subject: Incomplete Profile Notice",
                "Date: 04 Dec 2026",
                "Dear Karthik Reddy,",
                "We hereby notify you that your address proof is missing in this demo letter.",
                "Please submit a valid residential address so your review can be completed.",
                "ID Number: DEMO-607080",
                "Yours sincerely,",
                "Demo Customer Operations Team",
            ]
        ],
        size=(1150, 760),
        expected_fields={
            "name": "Karthik Reddy",
            "date": "04 Dec 2026",
            "id_number": "DEMO-607080",
            "address": None,
        },
        expected_status="manual_review",
        accent_color=(45, 65, 95),
        file_format="PDF",
        quality_tag="pdf_missing_fields",
    ),
]


def _load_body_font(size: int, prefer_telugu: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load an appropriate font, supporting Telugu script when available on macOS/Linux."""
    if prefer_telugu:
        telugu_candidates = (
            "/System/Library/Fonts/KohinoorTelugu.ttc",
            "/System/Library/Fonts/Supplemental/Telugu Sangam MN.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansTelugu-Regular.ttf",
        )
        for font_path in telugu_candidates:
            if Path(font_path).is_file():
                try:
                    return ImageFont.truetype(font_path, size=size)
                except OSError:
                    continue
    return ImageFont.load_default(size=size)


def render_document_image(
    title: str,
    lines: list[str],
    size: tuple[int, int] = (1100, 760),
    accent_color: tuple[int, int, int] = (20, 52, 102),
    skew_deg: float = 0.0,
    blur_radius: float = 0.0,
    low_contrast: bool = False,
    prefer_telugu_font: bool = False,
) -> Image.Image:
    """Render a synthetic document image with optional realistic scan distortions."""
    bg_color = (228, 230, 232) if low_contrast else (255, 255, 255)
    fg_color = (95, 95, 95) if low_contrast else (20, 20, 20)

    image = Image.new("RGB", size, color=bg_color)
    draw = ImageDraw.Draw(image)
    header_font = _load_body_font(30, prefer_telugu=prefer_telugu_font)
    body_font = _load_body_font(26, prefer_telugu=prefer_telugu_font)

    width, height = size
    draw.rectangle([(24, 24), (width - 24, height - 24)], outline=accent_color, width=3)
    draw.rectangle([(24, 24), (width - 24, 96)], fill=accent_color)
    draw.text((48, 44), title, fill="white", font=header_font)

    y = 135
    for line in lines:
        draw.text((52, y), line, fill=fg_color, font=body_font)
        y += 62

    if blur_radius > 0.0:
        image = image.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    if abs(skew_deg) >= 0.1:
        bgr = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
        center = (width / 2.0, height / 2.0)
        matrix = cv2.getRotationMatrix2D(center, skew_deg, 1.0)
        tilted = cv2.warpAffine(
            bgr,
            matrix,
            (width, height),
            flags=cv2.INTER_CUBIC,
            borderValue=(bg_color[2], bg_color[1], bg_color[0]),
        )
        image = Image.fromarray(cv2.cvtColor(tilted, cv2.COLOR_BGR2RGB))

    return image


EXTENDED_TELUGU_SAMPLES: list[SyntheticSampleSpec] = [
    SyntheticSampleSpec(
        filename="telugu_bilingual_form.png",
        document_type="form",
        title="HORIZON DEMO BANK - KYC దరఖాస్తు ఫారం",
        pages_lines=[
            [
                "Application Number: APP-918201",
                "పూర్తి పేరు: రవి కుమార్",
                "తేదీ: 2026-12-08",
                "గుర్తింపు సంఖ్య: KYC-509123",
                "చిరునామా: 12 బంజారా హిల్స్, హైదరాబాద్ 500034",
                "సంతకం: రవి కుమార్",
            ]
        ],
        size=(1120, 740),
        expected_fields={
            "name": "రవి కుమార్",
            "date": "2026-12-08",
            "id_number": "KYC-509123",
            "address": "12 బంజారా హిల్స్, హైదరాబాద్ 500034",
        },
        expected_status="auto_approved",
        accent_color=(20, 52, 102),
        quality_tag="telugu_bilingual_form",
    ),
    SyntheticSampleSpec(
        filename="telugu_id_card.png",
        document_type="id_card",
        title="FICTIONAL DEMO గుర్తింపు కార్డు",
        pages_lines=[
            [
                "డెమో ఐడి: DEMO-784512",
                "పేరు: లక్ష్మీ నారాయణ",
                "పుట్టిన తేదీ: 15/06/1994",
                "చిరునామా: 44 ఎంజీ రోడ్, విజయవాడ 520001",
            ]
        ],
        size=(1060, 580),
        expected_fields={
            "name": "లక్ష్మీ నారాయణ",
            "date": "15/06/1994",
            "id_number": "DEMO-784512",
            "address": "44 ఎంజీ రోడ్, విజయవాడ 520001",
        },
        expected_status="auto_approved",
        accent_color=(15, 45, 90),
        quality_tag="telugu_id_card",
    ),
]


def _write_sample_suite(
    specs: list[SyntheticSampleSpec],
    target_dir: Path,
    prefer_telugu_font: bool = False,
) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    created_paths: list[Path] = []
    ground_truth: dict[str, dict] = {}

    for spec in specs:
        rendered_pages = [
            render_document_image(
                title=spec.title if idx == 0 else f"{spec.title} (CONT.)",
                lines=page_lines,
                size=spec.size,
                accent_color=spec.accent_color,
                skew_deg=spec.skew_deg,
                blur_radius=spec.blur_radius,
                low_contrast=spec.low_contrast,
                prefer_telugu_font=prefer_telugu_font,
            )
            for idx, page_lines in enumerate(spec.pages_lines)
        ]

        out_path = target_dir / spec.filename
        if spec.file_format == "PDF":
            rendered_pages[0].save(
                out_path,
                format="PDF",
                save_all=True,
                append_images=rendered_pages[1:],
                resolution=200.0,
            )
        elif spec.file_format == "JPEG":
            rendered_pages[0].save(out_path, format="JPEG", quality=88)
        else:
            rendered_pages[0].save(out_path, format="PNG")

        created_paths.append(out_path)
        ground_truth[spec.filename] = {
            "document_type": spec.document_type,
            "expected_status": spec.expected_status,
            "quality_tag": spec.quality_tag,
            "page_count": len(rendered_pages),
            "fields": spec.expected_fields,
        }

    gt_path = target_dir / "ground_truth.json"
    gt_path.write_text(json.dumps(ground_truth, indent=2, ensure_ascii=False), encoding="utf-8")
    created_paths.append(gt_path)
    return created_paths


def generate_all_samples(output_dir: Path | None = None) -> list[Path]:
    """Generate all 16 core synthetic sample documents (PNG, JPEG, PDF) and ground_truth.json."""
    target_dir = output_dir or (PROJECT_ROOT / "datasets" / "sample")
    return _write_sample_suite(SYNTHETIC_SAMPLES, target_dir, prefer_telugu_font=False)


def generate_extended_telugu_samples(output_dir: Path | None = None) -> list[Path]:
    """Generate separate fictional Telugu/bilingual synthetic samples in datasets/extended/."""
    target_dir = output_dir or (PROJECT_ROOT / "datasets" / "extended")
    return _write_sample_suite(EXTENDED_TELUGU_SAMPLES, target_dir, prefer_telugu_font=True)


if __name__ == "__main__":
    paths = generate_all_samples() + generate_extended_telugu_samples()
    for p in paths:
        print(f"Generated: {p}")
