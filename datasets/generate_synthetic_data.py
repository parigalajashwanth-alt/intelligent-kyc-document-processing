"""Generate 100% fictional synthetic KYC sample documents for testing and demos."""

from dataclasses import dataclass
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from src.config import PROJECT_ROOT


@dataclass(frozen=True)
class SyntheticSampleSpec:
    """Definition of one fictional synthetic KYC document."""

    filename: str
    document_type: str
    title: str
    lines: list[str]
    size: tuple[int, int]
    expected_fields: dict[str, str | None]
    accent_color: tuple[int, int, int]


SYNTHETIC_SAMPLES: list[SyntheticSampleSpec] = [
    SyntheticSampleSpec(
        filename="sample_form.png",
        document_type="form",
        title="HORIZON DEMO BANK - KYC APPLICATION FORM",
        lines=[
            "Application Number: APP-881204",
            "Full Name: Aarav Sharma",
            "Date: 2026-12-08",
            "ID Number: KYC-104829",
            "Address: 42 MG Road,",
            "Bengaluru 560001",
            "Declaration: Demo synthetic form for testing only.",
            "Signature: Aarav Sharma",
        ],
        size=(1100, 760),
        expected_fields={
            "name": "Aarav Sharma",
            "date": "2026-12-08",
            "id_number": "KYC-104829",
            "address": "42 MG Road, Bengaluru 560001",
        },
        accent_color=(20, 52, 102),
    ),
    SyntheticSampleSpec(
        filename="sample_receipt.png",
        document_type="receipt",
        title="GREENLEAF DEMO MART - PAYMENT RECEIPT",
        lines=[
            "Receipt No: RCP-90124",
            "Invoice Date: 15-08-2025",
            "Customer Name: Meera Nair",
            "Address: 18 Park Street, Pune 411001",
            "Item: Office Supplies   Qty: 2   150.00",
            "Subtotal: 300.00",
            "Tax (GST 6%): 18.00",
            "Grand Total: 318.00",
            "Payment Method: Demo Card - Thank you for shopping",
        ],
        size=(1050, 760),
        expected_fields={
            "name": "Meera Nair",
            "date": "15-08-2025",
            "id_number": None,
            "address": "18 Park Street, Pune 411001",
        },
        accent_color=(30, 86, 65),
    ),
    SyntheticSampleSpec(
        filename="sample_id_card.png",
        document_type="id_card",
        title="FICTIONAL REPUBLIC - DEMO IDENTITY CARD",
        lines=[
            "Demo ID: DEMO-552190",
            "Cardholder Name: Kiran Rao",
            "Date of Birth: 14/05/1992",
            "Address: 74 Lake View Colony, Kurnool 518001",
            "Valid Thru: 14/05/2030",
        ],
        size=(1050, 560),
        expected_fields={
            "name": "Kiran Rao",
            "date": "14/05/1992",
            "id_number": "DEMO-552190",
            "address": "74 Lake View Colony, Kurnool 518001",
        },
        accent_color=(15, 45, 90),
    ),
    SyntheticSampleSpec(
        filename="sample_letter.png",
        document_type="letter",
        title="HORIZON DEMO BANK - OFFICIAL LETTER",
        lines=[
            "Subject: KYC Address Confirmation Notice",
            "Date: 08 Dec 2026",
            "Dear Rohan Verma,",
            "We hereby confirm that your fictional demo profile has been updated.",
            "Please review the enclosed summary for your records and future reference.",
            "ID Number: KYC-778210",
            "Address: 109 Cedar Avenue, Hyderabad 500081",
            "Yours sincerely,",
            "Demo Customer Operations Team",
        ],
        size=(1150, 820),
        expected_fields={
            "name": "Rohan Verma",
            "date": "08 Dec 2026",
            "id_number": "KYC-778210",
            "address": "109 Cedar Avenue, Hyderabad 500081",
        },
        accent_color=(45, 65, 95),
    ),
]


def render_document_image(
    title: str,
    lines: list[str],
    size: tuple[int, int] = (1100, 760),
    accent_color: tuple[int, int, int] = (20, 52, 102),
) -> Image.Image:
    """Render a clean synthetic document image onto a white canvas."""
    image = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(image)
    header_font = ImageFont.load_default(size=30)
    body_font = ImageFont.load_default(size=26)

    width, height = size
    draw.rectangle([(24, 24), (width - 24, height - 24)], outline=accent_color, width=3)
    draw.rectangle([(24, 24), (width - 24, 96)], fill=accent_color)
    draw.text((48, 44), title, fill="white", font=header_font)

    y = 135
    for line in lines:
        draw.text((52, y), line, fill=(20, 20, 20), font=body_font)
        y += 62
    return image


def generate_all_samples(output_dir: Path | None = None) -> list[Path]:
    """Generate all synthetic sample images and ground_truth.json."""
    target_dir = output_dir or (PROJECT_ROOT / "datasets" / "sample")
    target_dir.mkdir(parents=True, exist_ok=True)

    created_paths: list[Path] = []
    ground_truth: dict[str, dict] = {}

    for spec in SYNTHETIC_SAMPLES:
        img = render_document_image(
            title=spec.title,
            lines=spec.lines,
            size=spec.size,
            accent_color=spec.accent_color,
        )
        out_path = target_dir / spec.filename
        img.save(out_path, format="PNG")
        created_paths.append(out_path)
        ground_truth[spec.filename] = {
            "document_type": spec.document_type,
            "fields": spec.expected_fields,
        }

    gt_path = target_dir / "ground_truth.json"
    gt_path.write_text(json.dumps(ground_truth, indent=2), encoding="utf-8")
    created_paths.append(gt_path)
    return created_paths


if __name__ == "__main__":
    paths = generate_all_samples()
    for p in paths:
        print(f"Generated: {p}")
