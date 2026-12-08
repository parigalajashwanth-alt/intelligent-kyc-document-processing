"""Password hashing, signed session tokens, and role-based auth helpers."""

import base64
from dataclasses import dataclass
import getpass
import hashlib
import hmac
import json
import secrets
import time
from typing import Mapping, MutableMapping, Optional

_PBKDF2_ALGO = "sha256"
_PBKDF2_ITERATIONS = 310_000
_MIN_VERIFY_ITERATIONS = 100_000
_HASH_PREFIX = "pbkdf2_sha256"
_VALID_ROLES = {"customer", "reviewer", "admin", "public"}


class AuthError(ValueError):
    """Raised when authentication or token validation fails."""


class TokenExpiredError(AuthError):
    """Raised when a signed session token has expired."""


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified reviewer or admin identity decoded from a session token."""

    username: str
    role: str  # "reviewer" or "admin"
    jti: str
    exp: int


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    if not password:
        raise ValueError("Password cannot be empty.")
    actual_salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        _PBKDF2_ALGO,
        password.encode("utf-8"),
        actual_salt,
        _PBKDF2_ITERATIONS,
    )
    return f"{_HASH_PREFIX}${_PBKDF2_ITERATIONS}${actual_salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash in constant time."""
    if not password or not encoded_hash:
        return False
    try:
        prefix, iter_str, salt_hex, digest_hex = encoded_hash.strip().split("$", 3)
        if prefix != _HASH_PREFIX:
            return False
        iterations = int(iter_str)
        if iterations < _MIN_VERIFY_ITERATIONS:
            return False
        salt = bytes.fromhex(salt_hex)
        expected_digest = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    computed = hashlib.pbkdf2_hmac(
        _PBKDF2_ALGO,
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(computed, expected_digest)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(f"{segment}{padding}".encode("ascii"))


def create_access_token(
    username: str,
    role: str,
    secret_key: str,
    ttl_seconds: int = 3600,
    now_ts: Optional[int] = None,
) -> tuple[str, AuthenticatedUser]:
    """Create an HMAC-SHA256 signed session token with expiration."""
    if not secret_key:
        raise AuthError("Session signing secret is not configured.")
    if not username or role not in _VALID_ROLES:
        raise AuthError("Invalid token subject or role.")

    issued_at = int(time.time()) if now_ts is None else int(now_ts)
    expires_at = issued_at + max(1, int(ttl_seconds))
    jti = secrets.token_hex(12)

    header = {"alg": "HS256", "typ": "KYC_SESSION"}
    payload = {
        "sub": username,
        "role": role,
        "iat": issued_at,
        "exp": expires_at,
        "jti": jti,
    }
    header_b64 = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    token = f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"
    return token, AuthenticatedUser(username=username, role=role, jti=jti, exp=expires_at)


def prune_revoked_tokens(
    revoked_jtis: MutableMapping[str, int], now_ts: Optional[int] = None
) -> None:
    """Remove already-expired JTIs so revocation memory stays bounded."""
    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    expired = [jti for jti, exp in revoked_jtis.items() if exp <= current_ts]
    for jti in expired:
        revoked_jtis.pop(jti, None)


def verify_access_token(
    token: str,
    secret_key: str,
    revoked_jtis: Optional[Mapping[str, int] | set[str]] = None,
    now_ts: Optional[int] = None,
) -> AuthenticatedUser:
    """Verify token header, signature, expiration, and server-side revocation."""
    if not token or not secret_key:
        raise AuthError("Missing authentication token or signing secret.")
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthError("Malformed authentication token.")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(
        secret_key.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise AuthError("Invalid token signature encoding.") from exc

    if not hmac.compare_digest(actual_sig, expected_sig):
        raise AuthError("Invalid token signature.")

    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        if header.get("alg") != "HS256" or header.get("typ") != "KYC_SESSION":
            raise AuthError("Unsupported token header.")
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("Malformed token header.") from exc

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        username = str(payload["sub"]).strip()
        role = str(payload["role"]).strip()
        iat = int(payload["iat"])
        exp = int(payload["exp"])
        jti = str(payload["jti"]).strip()
    except Exception as exc:
        raise AuthError("Malformed token payload.") from exc

    if not username or not jti or role not in _VALID_ROLES:
        raise AuthError("Invalid token claims.")

    if revoked_jtis and jti in revoked_jtis:
        raise AuthError("Session has been logged out or revoked.")

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if iat > current_ts + 60:
        raise AuthError("Token issued-at timestamp is invalid.")
    if current_ts >= exp:
        raise TokenExpiredError("Session token has expired.")

    return AuthenticatedUser(username=username, role=role, jti=jti, exp=exp)


def authenticate_user(
    username: str,
    password: str,
    configured_users: Mapping[str, tuple[str, str]],
) -> Optional[tuple[str, str]]:
    """Authenticate username/password against configured {user: (role, pbkdf2_hash)}."""
    clean_user = (username or "").strip()
    user_entry = configured_users.get(clean_user)
    if user_entry is None:
        # Constant-time dummy check prevents timing differences on unknown usernames.
        verify_password(
            password or "",
            f"{_HASH_PREFIX}${_PBKDF2_ITERATIONS}${'00' * 16}${'00' * 32}",
        )
        return None

    role, stored_hash = user_entry
    if verify_password(password, stored_hash):
        return clean_user, role
    return None


def interactive_hash_password(min_length: int = 12) -> str:
    """Prompt securely via getpass (never CLI args) and return a PBKDF2 hash."""
    pw1 = getpass.getpass("Enter reviewer/admin password (hidden): ")
    if len(pw1) < min_length:
        raise ValueError(f"Password must be at least {min_length} characters.")
    pw2 = getpass.getpass("Confirm password (hidden): ")
    if not hmac.compare_digest(pw1, pw2):
        raise ValueError("Passwords do not match.")
    return hash_password(pw1)


if __name__ == "__main__":
    print(interactive_hash_password())
