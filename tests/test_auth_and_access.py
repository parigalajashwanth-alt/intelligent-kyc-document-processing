"""Phase 10A/10A.1 tests for public demo isolation, auth hardening, RBAC, CORS, and rate limits."""

import base64
from dataclasses import replace
import getpass
import json
from pathlib import Path
import time

from fastapi.testclient import TestClient

from app.main import create_app
from src.config import PROJECT_ROOT, get_settings
from src.security import (
    AuthError,
    TokenExpiredError,
    create_access_token,
    hash_password,
    interactive_hash_password,
    verify_access_token,
    verify_password,
)

SAMPLE_DIR = PROJECT_ROOT / "datasets" / "sample"


def _make_secured_app(
    tmp_path: Path,
    *,
    app_env: str = "development",
    session_secret: str = "test_signing_secret_32_bytes_minimum_ok",
    ttl_seconds: int = 3600,
    public_rate_limit: int = 20,
    login_rate_limit: int = 10,
    max_file_size_mb: int = 5,
    cors_origins: tuple[str, ...] = ("http://localhost:8501",),
    trust_proxy_headers: bool = False,
    users: dict[str, tuple[str, str]] | None = None,
):
    base_settings = get_settings()
    custom_settings = replace(
        base_settings,
        app_env=app_env,
        session_secret_key=session_secret,
        session_ttl_seconds=ttl_seconds,
        public_rate_limit_requests=public_rate_limit,
        public_rate_limit_window_sec=60,
        login_rate_limit_requests=login_rate_limit,
        login_rate_limit_window_sec=60,
        max_file_size_mb=max_file_size_mb,
        cors_allowed_origins=cors_origins,
        trust_proxy_headers=trust_proxy_headers,
    )
    default_users = (
        users
        if users is not None
        else {
            "alice_reviewer": ("reviewer", hash_password("StrongReviewerPass#1")),
            "bob_admin": ("admin", hash_password("StrongAdminPass#2")),
        }
    )
    return create_app(
        db_path=tmp_path / "auth_test.db",
        settings=custom_settings,
        configured_users=default_users,
    )


def test_password_hashing_interactive_getpass_and_token_verification(
    monkeypatch,
) -> None:
    h1 = hash_password("DemoSecret!99")
    h2 = hash_password("DemoSecret!99")
    assert h1.startswith("pbkdf2_sha256$310000$")
    assert h1 != h2
    assert verify_password("DemoSecret!99", h1) is True
    assert verify_password("WrongPass", h1) is False
    # Reject weak iteration count hash
    assert verify_password("DemoSecret!99", "pbkdf2_sha256$100$aa$bb") is False

    # Verify interactive getpass helper (no CLI --password argument)
    answers = iter(["MyVeryStrongPass!123", "MyVeryStrongPass!123"])
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: next(answers))
    interactive_hash = interactive_hash_password()
    assert verify_password("MyVeryStrongPass!123", interactive_hash) is True

    token, user = create_access_token(
        username="alice_reviewer",
        role="reviewer",
        secret_key="unit_test_secret_key",
        ttl_seconds=60,
        now_ts=1_000_000,
    )
    verified = verify_access_token(
        token, secret_key="unit_test_secret_key", now_ts=1_000_030
    )
    assert verified.username == "alice_reviewer"
    assert verified.role == "reviewer"

    # Malformed token rejected
    for bad in ("not-a-token", "a.b", "!!!.@@@.###"):
        try:
            verify_access_token(bad, secret_key="unit_test_secret_key")
            assert False, f"Expected AuthError for {bad}"
        except AuthError:
            pass

    # Modified header (e.g. alg=none) rejected
    _, payload_b64, sig_b64 = token.split(".")
    none_hdr = base64.urlsafe_b64encode(
        json.dumps({"alg": "none", "typ": "KYC_SESSION"}).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    try:
        verify_access_token(
            f"{none_hdr}.{payload_b64}.{sig_b64}",
            secret_key="unit_test_secret_key",
            now_ts=1_000_010,
        )
        assert False, "Expected AuthError for modified header"
    except AuthError:
        pass

    # Signature tampered
    try:
        verify_access_token(
            token[:-4] + "XXXX",
            secret_key="unit_test_secret_key",
            now_ts=1_000_030,
        )
        assert False, "Expected AuthError for tampered signature"
    except AuthError:
        pass

    # Expired token rejected
    try:
        verify_access_token(token, secret_key="unit_test_secret_key", now_ts=1_000_060)
        assert False, "Expected TokenExpiredError for expired token"
    except TokenExpiredError:
        pass

    # Revoked token rejected
    try:
        verify_access_token(
            token,
            secret_key="unit_test_secret_key",
            revoked_jtis={user.jti: user.exp},
            now_ts=1_000_010,
        )
        assert False, "Expected AuthError for revoked token"
    except AuthError:
        pass


def test_public_demo_uses_fictional_samples_and_is_isolated_from_reviewer_db(
    tmp_path: Path,
) -> None:
    app = _make_secured_app(tmp_path)
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["public_demo_mode"] is True
        assert health.json()["auth_configured"] is True

        # Public visitor lists pre-generated fictional samples
        samples_resp = client.get("/public/samples")
        assert samples_resp.status_code == 200
        assert samples_resp.json()["count"] == 16

        # Public visitor runs isolated demo on fictional sample
        demo_resp = client.post(
            "/public/process-sample",
            json={"sample_name": "sample_form.png"},
        )
        assert demo_resp.status_code == 200
        assert "KYC-104829" not in demo_resp.text
        body = demo_resp.json()
        assert body["persisted_to_reviewer_db"] is False
        assert body["document_type"] == "form"
        assert body["processing_status"] == "auto_approved"
        assert body["fields"]["id_number"]["value"] == "******4829"

        # Path traversal or unknown sample rejected safely
        assert (
            client.post(
                "/public/process-sample", json={"sample_name": "../../.env"}
            ).status_code
            == 404
        )

        # Authenticate as reviewer and verify reviewer DB was NOT polluted by public demo
        login = client.post(
            "/auth/login",
            json={"username": "alice_reviewer", "password": "StrongReviewerPass#1"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assert client.get("/documents", headers=headers).json()["count"] == 0
        assert client.get("/review-queue", headers=headers).json()["count"] == 0
        assert client.get("/audit-logs", headers=headers).json()["count"] == 0


def test_unauthenticated_access_blocked_on_all_protected_endpoints(
    tmp_path: Path,
) -> None:
    app = _make_secured_app(tmp_path)
    sample_bytes = (SAMPLE_DIR / "sample_form.png").read_bytes()

    with TestClient(app) as client:
        # Public visitor CANNOT upload arbitrary documents to /process
        r_upload = client.post(
            "/process",
            files={"file": ("sample_form.png", sample_bytes, "image/png")},
        )
        assert r_upload.status_code == 401

        protected_requests = [
            ("GET", "/auth/me", None),
            ("POST", "/auth/logout", None),
            ("GET", "/documents", None),
            ("GET", "/documents/doc_123", None),
            ("GET", "/review-queue", None),
            (
                "POST",
                "/documents/doc_123/review",
                {
                    "field_name": "id_number",
                    "action": "corrected",
                    "corrected_value": "KYC-555555",
                },
            ),
            ("GET", "/metrics", None),
            ("GET", "/audit-logs", None),
        ]
        for method, path, json_body in protected_requests:
            r = client.request(method, path, json=json_body)
            assert (
                r.status_code == 401
            ), f"Expected 401 for {method} {path}, got {r.status_code}"


def test_non_reviewer_role_forbidden_with_403(tmp_path: Path) -> None:
    secret = "test_signing_secret_32_bytes_minimum_ok"
    app = _make_secured_app(tmp_path, session_secret=secret)
    public_token, _ = create_access_token(
        username="public_guest", role="public", secret_key=secret, ttl_seconds=300
    )
    headers = {"Authorization": f"Bearer {public_token}"}

    with TestClient(app) as client:
        assert client.get("/review-queue", headers=headers).status_code == 403
        assert client.get("/metrics", headers=headers).status_code == 403
        assert client.get("/audit-logs", headers=headers).status_code == 403
        assert client.get("/documents", headers=headers).status_code == 403
        assert (
            client.post(
                "/process",
                headers=headers,
                files={
                    "file": (
                        "sample_form.png",
                        (SAMPLE_DIR / "sample_form.png").read_bytes(),
                        "image/png",
                    )
                },
            ).status_code
            == 403
        )


def test_valid_login_review_action_audit_actor_logout_and_headers(
    tmp_path: Path,
) -> None:
    app = _make_secured_app(tmp_path)
    with TestClient(app) as client:
        # Invalid password rejected
        bad_login = client.post(
            "/auth/login",
            json={"username": "alice_reviewer", "password": "WrongPassword!"},
        )
        assert bad_login.status_code == 401

        # Valid login succeeds
        login = client.post(
            "/auth/login",
            json={"username": "alice_reviewer", "password": "StrongReviewerPass#1"},
        )
        assert login.status_code == 200
        assert login.headers.get("cache-control") == "no-store"
        assert login.headers.get("x-content-type-options") == "nosniff"
        assert login.headers.get("x-frame-options") == "DENY"

        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Authorized reviewer uploads form requiring review
        proc = client.post(
            "/process",
            headers=headers,
            files={
                "file": (
                    "form_missing_id.png",
                    (SAMPLE_DIR / "form_missing_id.png").read_bytes(),
                    "image/png",
                )
            },
        )
        assert proc.status_code == 200
        doc_id = proc.json()["document"]["document_ref_id"]

        # Reviewer corrects field; audit actor comes strictly from verified token
        review_resp = client.post(
            f"/documents/{doc_id}/review",
            headers=headers,
            json={
                "field_name": "id_number",
                "action": "corrected",
                "corrected_value": "DEMO-771122",
                "comment": "Verified synthetic ID",
            },
        )
        assert review_resp.status_code == 200
        assert "DEMO-771122" not in review_resp.text
        assert (
            review_resp.json()["document"]["fields"]["id_number"]["value"]
            == "*******1122"
        )

        audit = client.get(f"/audit-logs?document_id={doc_id}", headers=headers).json()
        assert audit["events"][0]["actor_id"] == "alice_reviewer"
        assert audit["events"][0]["action_type"] == "REVIEW_CORRECTED"

        # Logout revokes token immediately
        assert client.post("/auth/logout", headers=headers).status_code == 200
        assert client.get("/review-queue", headers=headers).status_code == 401


def test_session_expiration_enforced(tmp_path: Path) -> None:
    app = _make_secured_app(tmp_path, ttl_seconds=1)
    with TestClient(app) as client:
        login = client.post(
            "/auth/login",
            json={"username": "alice_reviewer", "password": "StrongReviewerPass#1"},
        )
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/auth/me", headers=headers).status_code == 200
        time.sleep(1.1)
        expired_resp = client.get("/auth/me", headers=headers)
        assert expired_resp.status_code == 401


def test_rate_limiting_proxy_ip_and_bounded_upload_limit(tmp_path: Path) -> None:
    app = _make_secured_app(
        tmp_path,
        public_rate_limit=2,
        login_rate_limit=2,
        max_file_size_mb=1,
        trust_proxy_headers=True,
    )
    with TestClient(app, client=("10.0.0.1", 50000)) as client:
        # Login as reviewer to test bounded upload size limit
        login = client.post(
            "/auth/login",
            json={"username": "alice_reviewer", "password": "StrongReviewerPass#1"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (1024 * 1024 + 50))
        r_big = client.post(
            "/process",
            headers=headers,
            files={"file": ("big.png", oversized, "image/png")},
        )
        assert r_big.status_code == 413

        # Public sample rate limiting separated by trusted X-Forwarded-For IP
        for _ in range(2):
            assert (
                client.post(
                    "/public/process-sample",
                    headers={"X-Forwarded-For": "203.0.113.10"},
                    json={"sample_name": "sample_form.png"},
                ).status_code
                == 200
            )
        r_429 = client.post(
            "/public/process-sample",
            headers={"X-Forwarded-For": "203.0.113.10"},
            json={"sample_name": "sample_form.png"},
        )
        assert r_429.status_code == 429
        assert "Retry-After" in r_429.headers

        # Different client IP still allowed
        assert (
            client.post(
                "/public/process-sample",
                headers={"X-Forwarded-For": "203.0.113.20"},
                json={"sample_name": "sample_form.png"},
            ).status_code
            == 200
        )

        # Login brute-force rate limit
        for _ in range(2):
            assert (
                client.post(
                    "/auth/login",
                    headers={"X-Forwarded-For": "198.51.100.5"},
                    json={"username": "alice_reviewer", "password": "bad"},
                ).status_code
                == 401
            )
        assert (
            client.post(
                "/auth/login",
                headers={"X-Forwarded-For": "198.51.100.5"},
                json={"username": "alice_reviewer", "password": "bad"},
            ).status_code
            == 429
        )


def test_production_hardening_short_secret_disabled_docs_and_cors(
    tmp_path: Path,
) -> None:
    # Short (<32-char) secret in production must fail closed
    app = _make_secured_app(
        tmp_path,
        app_env="production",
        session_secret="too-short-secret",
        cors_origins=("https://kyc-demo.streamlit.app", "*"),
    )
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["auth_configured"] is False

        # Swagger/OpenAPI disabled in production
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

        assert (
            client.post(
                "/auth/login",
                json={"username": "alice_reviewer", "password": "StrongReviewerPass#1"},
            ).status_code
            == 503
        )

        # Allowed origin gets CORS header; wildcard stripped in prod; evil origin blocked
        ok_cors = client.options(
            "/public/process-sample",
            headers={
                "Origin": "https://kyc-demo.streamlit.app",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert (
            ok_cors.headers.get("access-control-allow-origin")
            == "https://kyc-demo.streamlit.app"
        )

        bad_cors = client.options(
            "/public/process-sample",
            headers={
                "Origin": "https://attacker.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert bad_cors.headers.get("access-control-allow-origin") is None


def test_internal_error_handler_masks_stack_trace_and_paths(tmp_path: Path) -> None:
    app = _make_secured_app(tmp_path)

    @app.get("/_test_crash")
    def _boom() -> None:
        raise RuntimeError("/Users/secret/path/kyc_records.db failed")

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/_test_crash")
        assert resp.status_code == 500
        assert resp.json() == {"detail": "Internal server error."}
        assert "/Users/secret" not in resp.text


def test_public_sample_blocks_symlinks_and_arbitrary_paths(tmp_path: Path) -> None:
    sample_dir = tmp_path / "samples"
    sample_dir.mkdir()
    outside_secret = tmp_path / "outside_secret.png"
    outside_secret.write_bytes((SAMPLE_DIR / "sample_form.png").read_bytes())

    symlink_sample = sample_dir / "linked_sample.png"
    symlink_sample.symlink_to(outside_secret)

    manifest = {
        "linked_sample.png": {
            "document_type": "form",
            "quality_tag": "symlink",
            "page_count": 1,
        }
    }
    (sample_dir / "ground_truth.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    base_settings = get_settings()
    custom_settings = replace(
        base_settings,
        session_secret_key="test_signing_secret_32_bytes_minimum_ok",
    )
    app = create_app(
        db_path=tmp_path / "symlink_test.db",
        settings=custom_settings,
        configured_users={},
        sample_dir=sample_dir,
    )
    with TestClient(app) as client:
        # Symlink inside sample_dir must be rejected with 400
        r_sym = client.post(
            "/public/process-sample", json={"sample_name": "linked_sample.png"}
        )
        assert r_sym.status_code == 400

        # Arbitrary filesystem paths must be rejected (404 for unknown short path, 422 for >120 chars)
        r_short_abs = client.post(
            "/public/process-sample",
            json={"sample_name": "/etc/passwd"},
        )
        assert r_short_abs.status_code == 404

        r_long_abs = client.post(
            "/public/process-sample",
            json={"sample_name": str(outside_secret)},
        )
        assert r_long_abs.status_code in {400, 404, 422}


def test_untrusted_proxy_headers_cannot_spoof_rate_limit(tmp_path: Path) -> None:
    # 1. With trust_proxy_headers=False, attacker changing X-Forwarded-For / True-Client-IP
    # still shares the same rate-limit bucket and hits 429.
    app_untrusted = _make_secured_app(
        tmp_path / "untrusted",
        public_rate_limit=2,
        trust_proxy_headers=False,
    )
    with TestClient(app_untrusted) as client:
        for spoof_ip in ("198.51.100.1", "198.51.100.2"):
            assert (
                client.post(
                    "/public/process-sample",
                    headers={
                        "X-Forwarded-For": spoof_ip,
                        "True-Client-IP": spoof_ip,
                    },
                    json={"sample_name": "sample_form.png"},
                ).status_code
                == 200
            )
        r_blocked = client.post(
            "/public/process-sample",
            headers={
                "X-Forwarded-For": "198.51.100.3",
                "True-Client-IP": "198.51.100.3",
            },
            json={"sample_name": "sample_form.png"},
        )
        assert r_blocked.status_code == 429

    # 2. With trust_proxy_headers=True and a trusted internal proxy peer (10.0.0.1):
    # True-Client-IP is honored, and prepending a spoofed leftmost X-Forwarded-For IP
    # cannot bypass the real client IP.
    app_render = _make_secured_app(
        tmp_path / "render",
        public_rate_limit=2,
        trust_proxy_headers=True,
    )
    with TestClient(app_render, client=("10.0.0.1", 50000)) as client:
        # Attacker prepends different fake leftmost IPs, but real edge IP is 203.0.113.50
        for fake_left in ("1.1.1.1", "8.8.8.8"):
            assert (
                client.post(
                    "/public/process-sample",
                    headers={"X-Forwarded-For": f"{fake_left}, 203.0.113.50, 10.0.0.5"},
                    json={"sample_name": "sample_form.png"},
                ).status_code
                == 200
            )
        r_spoof_blocked = client.post(
            "/public/process-sample",
            headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.50, 10.0.0.5"},
            json={"sample_name": "sample_form.png"},
        )
        assert r_spoof_blocked.status_code == 429

        # Render True-Client-IP cleanly distinguishes a distinct client
        assert (
            client.post(
                "/public/process-sample",
                headers={"True-Client-IP": "203.0.113.77"},
                json={"sample_name": "sample_form.png"},
            ).status_code
            == 200
        )

    # 3. Even with trust_proxy_headers=True, a direct public non-proxy peer (198.51.100.99)
    # cannot spoof True-Client-IP or X-Forwarded-For.
    app_direct_peer = _make_secured_app(
        tmp_path / "direct_peer",
        public_rate_limit=2,
        trust_proxy_headers=True,
    )
    with TestClient(app_direct_peer, client=("198.51.100.99", 50000)) as client:
        for spoof_ip in ("203.0.113.10", "203.0.113.11"):
            assert (
                client.post(
                    "/public/process-sample",
                    headers={
                        "True-Client-IP": spoof_ip,
                        "X-Forwarded-For": spoof_ip,
                    },
                    json={"sample_name": "sample_form.png"},
                ).status_code
                == 200
            )
        assert (
            client.post(
                "/public/process-sample",
                headers={
                    "True-Client-IP": "203.0.113.12",
                    "X-Forwarded-For": "203.0.113.12",
                },
                json={"sample_name": "sample_form.png"},
            ).status_code
            == 429
        )


def test_production_health_check_safe_and_complete(tmp_path: Path) -> None:
    app = _make_secured_app(
        tmp_path,
        app_env="production",
        session_secret="prod_secret_at_least_32_characters_long_1234",
    )
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["database"] == "ok"
        assert body["tesseract_available"] is True
        assert body["auth_configured"] is True
        # Ensure internal paths or hashes never appear in health response
        assert "kyc_records.db" not in resp.text
        assert "pbkdf2" not in resp.text


def test_proxy_chain_edge_cases_duplicate_malformed_and_public_proxies(
    tmp_path: Path,
) -> None:
    from starlette.requests import Request as StarletteRequest

    from app.main import _build_trusted_proxy_networks, _client_key

    def _fake_request(
        peer_ip: str, raw_headers: list[tuple[bytes, bytes]]
    ) -> StarletteRequest:
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/public/process-sample",
            "headers": raw_headers,
            "client": (peer_ip, 44321),
        }
        return StarletteRequest(scope)

    default_nets = _build_trusted_proxy_networks(())

    # 1. Multiple trusted private proxies: rightmost non-internal is visitor IP
    req_multi_priv = _fake_request(
        "10.0.0.5",
        [(b"x-forwarded-for", b"203.0.113.50, 172.16.0.10, 10.0.0.5")],
    )
    assert _client_key(req_multi_priv, True, default_nets) == "203.0.113.50"

    # 2. Public intermediate proxy NOT in TRUSTED_PROXY_CIDRS stops at that public proxy
    req_pub_untrusted = _fake_request(
        "10.226.90.65",
        [(b"x-forwarded-for", b"81.97.145.24, 172.71.195.123, 10.226.90.65")],
    )
    assert _client_key(req_pub_untrusted, True, default_nets) == "172.71.195.123"

    # When public proxy CIDR is explicitly trusted via TRUSTED_PROXY_CIDRS, resolves visitor
    cf_nets = _build_trusted_proxy_networks(("172.71.195.0/24",))
    assert _client_key(req_pub_untrusted, True, cf_nets) == "81.97.145.24"

    # 3. Malformed X-Forwarded-For entries skipped safely
    req_malformed = _fake_request(
        "10.0.0.5",
        [(b"x-forwarded-for", b"not-an-ip, 203.0.113.50, ;bad;, 10.0.0.5")],
    )
    assert _client_key(req_malformed, True, default_nets) == "203.0.113.50"

    # 4. Duplicate X-Forwarded-For headers flattened via getlist() (attacker cannot spoof first header)
    req_dup_xff = _fake_request(
        "10.0.0.5",
        [
            (b"x-forwarded-for", b"1.1.1.1"),
            (b"x-forwarded-for", b"203.0.113.50, 10.0.0.5"),
        ],
    )
    assert _client_key(req_dup_xff, True, default_nets) == "203.0.113.50"

    # 5. Duplicate True-Client-IP headers treated as ambiguous and ignored in favor of safe XFF
    req_dup_tci = _fake_request(
        "10.0.0.5",
        [
            (b"true-client-ip", b"1.1.1.1"),
            (b"true-client-ip", b"203.0.113.50"),
            (b"x-forwarded-for", b"203.0.113.50, 10.0.0.5"),
        ],
    )
    assert _client_key(req_dup_tci, True, default_nets) == "203.0.113.50"

    # 6. Direct untrusted public peer sending True-Client-IP + CF-Connecting-IP + XFF is ignored
    req_direct_spoof = _fake_request(
        "198.51.100.99",
        [
            (b"true-client-ip", b"1.1.1.1"),
            (b"cf-connecting-ip", b"8.8.8.8"),
            (b"x-forwarded-for", b"9.9.9.9"),
        ],
    )
    assert _client_key(req_direct_spoof, True, default_nets) == "198.51.100.99"
    assert _client_key(req_direct_spoof, False, default_nets) == "198.51.100.99"
