"""Tests for multi-portal RBAC, customer isolation, web UI, Telugu OCR/fallback, and Postman assets."""

import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from datasets.generate_synthetic_data import render_document_image
from src.config import PROJECT_ROOT
from src.extraction import extract_document_info
from src.ocr_engine import (
    BoundingBox,
    DocumentOCRResult,
    OCRLine,
    OCRWord,
    PageOCRResult,
    get_available_ocr_languages,
    process_document_bytes,
    resolve_ocr_languages_with_status,
)
from src.security import hash_password
from src.validation import validate_and_route_document

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"
EXTENDED_DIR = PROJECT_ROOT / "datasets" / "extended"


@pytest.fixture()
def multiportal_client(tmp_path: Path) -> TestClient:
    app = create_app(
        db_path=tmp_path / "multiportal.db",
        configured_users={
            "cust_alpha": ("customer", hash_password("CustAlphaPass#1")),
            "cust_beta": ("customer", hash_password("CustBetaPass#2")),
            "rev_priya": ("reviewer", hash_password("RevPriyaPass#3")),
            "adm_arjun": ("admin", hash_password("AdmArjunPass#4")),
        },
    )
    with TestClient(app) as tc:
        yield tc


def _auth_header(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post(
        "/auth/login",
        json={"username": username, "password": password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_web_portal_routes_assets_and_public_previews(
    multiportal_client: TestClient,
) -> None:
    for route in ("/", "/demo", "/customer", "/reviewer", "/admin"):
        r = multiportal_client.get(route)
        assert r.status_code == 200
        assert "VeriFlow KYC" in r.text

    assert multiportal_client.get("/web-assets/styles.css").status_code == 200
    assert multiportal_client.get("/web-assets/app.js").status_code == 200

    png_prev = multiportal_client.get("/public/samples/sample_form.png/preview")
    assert png_prev.status_code == 200
    assert png_prev.headers["content-type"] == "image/png"
    assert png_prev.content.startswith(b"\x89PNG\r\n\x1a\n")

    pdf_prev = multiportal_client.get("/public/samples/form_multipage.pdf/preview")
    assert pdf_prev.status_code == 200
    assert pdf_prev.headers["content-type"] == "image/png"

    assert (
        multiportal_client.get("/public/samples/../../.env/preview").status_code
        in {400, 404}
    )

    bench_resp = multiportal_client.get("/public/benchmarks")
    assert bench_resp.status_code == 200
    assert "proposed" in bench_resp.json()


def test_customer_registration_cannot_escalate_privileges(
    multiportal_client: TestClient,
) -> None:
    # Attempt to pass role='admin' in registration payload -> rejected (422 extra_forbidden)
    esc = multiportal_client.post(
        "/auth/register",
        json={
            "username": "attacker_user",
            "password": "StrongPassword#99",
            "role": "admin",
        },
    )
    assert esc.status_code == 422

    # Legitimate customer registration creates role='customer' only
    reg = multiportal_client.post(
        "/auth/register",
        json={
            "username": "cust_gamma",
            "password": "GammaPassword#99",
            "display_name": "Gamma Customer",
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["user"]["username"] == "cust_gamma"
    assert body["user"]["role"] == "customer"
    gamma_headers = {"Authorization": f"Bearer {body['access_token']}"}

    # Newly registered customer CANNOT access reviewer or admin endpoints
    assert multiportal_client.get("/review-queue", headers=gamma_headers).status_code == 403
    assert multiportal_client.get("/admin/users", headers=gamma_headers).status_code == 403

    # Duplicate username rejected with 409
    dup = multiportal_client.post(
        "/auth/register",
        json={"username": "cust_gamma", "password": "GammaPassword#99"},
    )
    assert dup.status_code == 409


def test_customer_data_isolation_and_cross_portal_workflow(
    multiportal_client: TestClient,
) -> None:
    h_alpha = _auth_header(multiportal_client, "cust_alpha", "CustAlphaPass#1")
    h_beta = _auth_header(multiportal_client, "cust_beta", "CustBetaPass#2")
    h_rev = _auth_header(multiportal_client, "rev_priya", "RevPriyaPass#3")
    h_adm = _auth_header(multiportal_client, "adm_arjun", "AdmArjunPass#4")

    # Alpha uploads a form missing ID -> manual_review
    r_alpha = multiportal_client.post(
        "/process",
        headers=h_alpha,
        files={
            "file": (
                "form_missing_id.png",
                (SAMPLE_DIR / "form_missing_id.png").read_bytes(),
                "image/png",
            )
        },
    )
    assert r_alpha.status_code == 200
    alpha_doc_id = r_alpha.json()["document"]["document_ref_id"]
    assert r_alpha.json()["document"]["owner_username"] == "cust_alpha"
    assert r_alpha.json()["document"]["processing_status"] == "manual_review"

    # Beta uploads sample_form.png -> auto_approved
    r_beta = multiportal_client.post(
        "/process",
        headers=h_beta,
        files={
            "file": (
                "sample_form.png",
                (SAMPLE_DIR / "sample_form.png").read_bytes(),
                "image/png",
            )
        },
    )
    assert r_beta.status_code == 200
    beta_doc_id = r_beta.json()["document"]["document_ref_id"]

    # Server-side customer isolation: Alpha sees ONLY Alpha's document
    alpha_list = multiportal_client.get("/documents", headers=h_alpha).json()
    assert alpha_list["count"] == 1
    assert alpha_list["documents"][0]["document_ref_id"] == alpha_doc_id

    beta_list = multiportal_client.get("/documents", headers=h_beta).json()
    assert beta_list["count"] == 1
    assert beta_list["documents"][0]["document_ref_id"] == beta_doc_id

    # Cross-customer document access blocked with 403
    assert (
        multiportal_client.get(
            f"/documents/{beta_doc_id}", headers=h_alpha
        ).status_code
        == 403
    )
    assert (
        multiportal_client.get(
            f"/documents/{alpha_doc_id}", headers=h_beta
        ).status_code
        == 403
    )

    # Customer blocked from all reviewer/admin endpoints
    for path in (
        "/review-queue",
        "/metrics",
        "/audit-logs",
        "/admin/analytics",
        "/admin/users",
    ):
        assert multiportal_client.get(path, headers=h_alpha).status_code == 403

    # Customer metrics scoped to that customer only
    alpha_metrics = multiportal_client.get("/customer/metrics", headers=h_alpha).json()
    assert alpha_metrics["total_documents"] == 1
    assert alpha_metrics["needs_human_review"] == 1

    # Reviewer sees both documents, analytics, and corrects Alpha's document
    assert multiportal_client.get("/documents", headers=h_rev).json()["count"] == 2
    assert multiportal_client.get("/admin/analytics", headers=h_rev).status_code == 200
    assert multiportal_client.get("/admin/users", headers=h_rev).status_code == 403

    rev_action = multiportal_client.post(
        f"/documents/{alpha_doc_id}/review",
        headers=h_rev,
        json={
            "field_name": "id_number",
            "action": "corrected",
            "corrected_value": "KYC-774411",
            "comment": "Verified via reviewer console",
        },
    )
    assert rev_action.status_code == 200
    assert rev_action.json()["document"]["processing_status"] == "reviewed_approved"
    assert "KYC-774411" not in rev_action.text

    # Alpha inspects their updated document and sees masked correction
    alpha_updated = multiportal_client.get(
        f"/documents/{alpha_doc_id}", headers=h_alpha
    ).json()
    assert alpha_updated["processing_status"] == "reviewed_approved"
    assert alpha_updated["fields"]["id_number"]["value"] == "******4411"

    # Admin manages users without exposing password hashes
    adm_users = multiportal_client.get("/admin/users", headers=h_adm)
    assert adm_users.status_code == 200
    assert "pbkdf2" not in adm_users.text
    assert adm_users.json()["count"] >= 4

    new_rev = multiportal_client.post(
        "/admin/users",
        headers=h_adm,
        json={
            "username": "rev_new_01",
            "role": "reviewer",
            "display_name": "New Reviewer",
            "password": "NewReviewerPass#99",
        },
    )
    assert new_rev.status_code == 201

    # Deactivate new reviewer and verify login fails
    toggle = multiportal_client.patch(
        "/admin/users/rev_new_01",
        headers=h_adm,
        json={"is_active": False},
    )
    assert toggle.status_code == 200
    disabled_login = multiportal_client.post(
        "/auth/login",
        json={"username": "rev_new_01", "password": "NewReviewerPass#99"},
    )
    assert disabled_login.status_code == 401


def test_telugu_ocr_language_fallback_and_manual_review_routing() -> None:
    available = set(get_available_ocr_languages())
    resolved, fallback_used, missing, notice = resolve_ocr_languages_with_status("eng+tel")
    assert "eng" in resolved

    sample_bytes = (EXTENDED_DIR / "telugu_bilingual_form.png").read_bytes()
    ocr_res = process_document_bytes(
        file_bytes=sample_bytes,
        filename="telugu_bilingual_form.png",
        languages="eng+tel",
    )
    extracted = extract_document_info(ocr_res)
    validated = validate_and_route_document(extracted)

    if "tel" not in available:
        assert fallback_used is True
        assert "tel" in missing
        assert notice is not None
        assert ocr_res.language_fallback_used is True
        # Safe fallback: must NOT auto-approve when Telugu pack is missing
        assert validated["document_status"] == "manual_review"
        assert validated["language_fallback_used"] is True
    else:
        assert fallback_used is False
        assert validated["document_type"] == "form"


def test_telugu_script_classification_extraction_and_validation_e2e() -> None:
    """Verify Telugu classification, field extraction, validation, and low-confidence fallback."""
    def _make_line(text: str, y: int, conf: float = 0.91) -> OCRLine:
        words = []
        x = 40
        for idx, token in enumerate(text.split(), start=1):
            w = max(20, len(token) * 14)
            words.append(
                OCRWord(
                    text=token,
                    confidence=conf,
                    bbox=BoundingBox(x=x, y=y, width=w, height=24),
                    block_num=1,
                    par_num=1,
                    line_num=y,
                    word_num=idx,
                )
            )
            x += w + 10
        return OCRLine(
            text=text,
            confidence=conf,
            bbox=BoundingBox(x=40, y=y, width=x - 40, height=24),
            words=words,
        )

    tel_lines = [
        _make_line("KYC దరఖాస్తు ఫారం", 40, 0.93),
        _make_line("పూర్తి పేరు: రవి కుమార్", 90, 0.92),
        _make_line("తేదీ: 2026-12-08", 140, 0.95),
        _make_line("గుర్తింపు సంఖ్య: KYC-509123", 190, 0.94),
        _make_line("చిరునామా: 12 బంజారా హిల్స్, హైదరాబాద్ 500034", 240, 0.90),
        _make_line("సంతకం: రవి కుమార్", 290, 0.91),
    ]
    page = PageOCRResult(
        page_number=1,
        width=1000,
        height=600,
        full_text="\n".join(l.text for l in tel_lines),
        words=[w for l in tel_lines for w in l.words],
        lines=tel_lines,
        average_confidence=0.92,
        processing_time_sec=0.14,
        blur_score=220.0,
        is_blurry=False,
        skew_angle_deg=0.0,
        deskewed=False,
        enhanced=False,
    )
    doc_ocr = DocumentOCRResult(
        filename="telugu_form.png",
        file_type="png",
        page_count=1,
        pages=[page],
        full_text=page.full_text,
        average_confidence=0.92,
        total_processing_time_sec=0.14,
        pages_per_minute=428.5,
        languages_used="eng+tel",
        requested_languages="eng+tel",
        language_fallback_used=False,
    )
    extracted = extract_document_info(doc_ocr)
    assert extracted["document_type"] == "form"
    assert extracted["fields"]["name"]["value"] == "రవి కుమార్"
    assert extracted["fields"]["date"]["value"] == "2026-12-08"
    assert extracted["fields"]["id_number"]["value"] == "KYC-509123"
    assert "హైదరాబాద్" in extracted["fields"]["address"]["value"]

    validated_ok = validate_and_route_document(extracted, confidence_threshold=0.75)
    assert validated_ok["document_status"] == "auto_approved"

    # Low-confidence Telugu OCR must safely route to manual_review
    low_conf_lines = [_make_line(l.text, l.bbox.y, conf=0.52) for l in tel_lines]
    low_page = PageOCRResult(
        page_number=1,
        width=1000,
        height=600,
        full_text="\n".join(l.text for l in low_conf_lines),
        words=[w for l in low_conf_lines for w in l.words],
        lines=low_conf_lines,
        average_confidence=0.52,
        processing_time_sec=0.14,
        blur_score=65.0,
        is_blurry=True,
        skew_angle_deg=0.0,
        deskewed=False,
        enhanced=True,
    )
    low_doc = DocumentOCRResult(
        filename="telugu_low_conf.png",
        file_type="png",
        page_count=1,
        pages=[low_page],
        full_text=low_page.full_text,
        average_confidence=0.52,
        total_processing_time_sec=0.14,
        pages_per_minute=428.5,
        languages_used="eng+tel",
        requested_languages="eng+tel",
        language_fallback_used=False,
    )
    low_ext = extract_document_info(low_doc)
    low_val = validate_and_route_document(low_ext, confidence_threshold=0.75)
    assert low_val["document_status"] == "manual_review"
    assert "name" in low_val["low_confidence_fields"]


def test_postman_collection_and_environment_valid() -> None:
    col_path = PROJECT_ROOT / "docs" / "postman_collection.json"
    env_path = PROJECT_ROOT / "docs" / "postman_environment.json"
    assert col_path.is_file()
    assert env_path.is_file()

    col = json.loads(col_path.read_text(encoding="utf-8"))
    env = json.loads(env_path.read_text(encoding="utf-8"))

    assert "schema.getpostman.com/json/collection/v2.1.0" in col["info"]["schema"]
    assert len(col["item"]) == 5
    env_keys = {v["key"] for v in env["values"]}
    assert {"base_url", "customer_username", "reviewer_username", "admin_username"} <= env_keys
