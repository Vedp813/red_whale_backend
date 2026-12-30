from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
import time
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

GOOGLE_CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
)
EMAIL_JWT_ISSUER = "redwhale-email-auth"
EMAIL_JWT_TTL_SECONDS = 30 * 24 * 3600  # 30 days

_cached_certs: Dict[str, str] = {}
_cached_certs_expiry: float = 0.0
_cached_certs_last_fetch: float = 0.0

bearer_scheme = HTTPBearer(auto_error=False)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def get_jwt_signing_secret() -> bytes:
    """Resolves a strong HMAC-SHA256 secret for first-party Email Auth & signed upload URLs."""
    explicit = (os.getenv("JWT_SECRET") or "").strip()
    if explicit:
        return explicit.encode("utf-8")

    fb_creds = (os.getenv("FIREBASE_CREDENTIALS_JSON") or "").strip()
    if fb_creds:
        return hashlib.sha256(f"redwhale-v2-jwt:{fb_creds}".encode("utf-8")).digest()

    mongo_uri = (os.getenv("MONGODB_URI") or "").strip()
    if mongo_uri and mongo_uri.lower() != "memory":
        return hashlib.sha256(f"redwhale-v2-jwt:{mongo_uri}".encode("utf-8")).digest()

    return b"redwhale-dev-only-hmac-secret-do-not-use-in-prod-32b"


def create_email_jwt(uid: str, email: str) -> str:
    """Mints an HS256 JWT for Email/Password authenticated users without requiring C extensions."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": EMAIL_JWT_ISSUER,
        "sub": uid,
        "uid": uid,
        "email": email,
        "auth_provider": "email",
        "iat": now,
        "exp": now + EMAIL_JWT_TTL_SECONDS,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(get_jwt_signing_secret(), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def _verify_email_jwt(token: str) -> Dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = hmac.new(get_jwt_signing_secret(), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(parts[2])
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid JWT signature")

    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Malformed JWT payload")
    if payload.get("iss") != EMAIL_JWT_ISSUER:
        raise ValueError("Invalid JWT issuer")
    now = int(time.time())
    raw_exp = payload.get("exp")
    if not isinstance(raw_exp, (int, float)) or int(raw_exp) <= now:
        raise ValueError("Token has expired")
    uid = payload.get("uid")
    if not isinstance(uid, str) or not uid.strip():
        raise ValueError("Missing token UID")
    return payload


def _fetch_google_cert_pem(kid: str) -> str:
    global _cached_certs, _cached_certs_expiry, _cached_certs_last_fetch
    import httpx

    now = time.monotonic()
    should_refresh = (
        not _cached_certs
        or now >= _cached_certs_expiry
        or (kid not in _cached_certs and (now - _cached_certs_last_fetch) >= 60.0)
    )
    if should_refresh:
        resp = httpx.get(GOOGLE_CERTS_URL, timeout=10.0)
        resp.raise_for_status()
        _cached_certs = resp.json()
        _cached_certs_expiry = now + 3600.0
        _cached_certs_last_fetch = now

    cert_pem = _cached_certs.get(kid)
    if not cert_pem:
        raise ValueError("Unknown Firebase signing key (kid)")
    return cert_pem


def _verify_rs256_with_openssl(signing_input: bytes, signature: bytes, cert_pem: str) -> None:
    """Fallback cryptographic RS256 verifier using system OpenSSL when Python cryptography wheel isn't present."""
    with tempfile.TemporaryDirectory() as tmp:
        cert_file = os.path.join(tmp, "cert.pem")
        pubkey_file = os.path.join(tmp, "pubkey.pem")
        sig_file = os.path.join(tmp, "sig.bin")

        with open(cert_file, "w", encoding="utf-8") as f:
            f.write(cert_pem)
        with open(sig_file, "wb") as f:
            f.write(signature)

        pub_res = subprocess.run(
            ["openssl", "x509", "-pubkey", "-noout", "-in", cert_file],
            capture_output=True,
            check=True,
        )
        with open(pubkey_file, "wb") as f:
            f.write(pub_res.stdout)

        verify_res = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", pubkey_file, "-signature", sig_file],
            input=signing_input,
            capture_output=True,
        )
        if verify_res.returncode != 0:
            raise ValueError("Invalid RSA-SHA256 JWT signature")


def _verify_via_google_x509(token: str) -> Dict[str, Any]:
    project_id = (os.getenv("FIREBASE_PROJECT_ID") or "redwhale-backend").strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")

    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    if not isinstance(header, dict) or header.get("alg") != "RS256":
        raise ValueError("Unexpected JWT alg")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise ValueError("Missing kid header")

    cert_pem = _fetch_google_cert_pem(kid)

    try:
        import jwt
        from cryptography.x509 import load_pem_x509_certificate

        cert = load_pem_x509_certificate(cert_pem.encode("utf-8"))
        decoded = jwt.decode(
            token,
            cert.public_key(),
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
        )
    except ImportError:
        signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        signature = _b64url_decode(parts[2])
        _verify_rs256_with_openssl(signing_input, signature, cert_pem)

        decoded = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("Malformed JWT payload")
        now = int(time.time())
        if int(decoded.get("exp", 0)) <= now - 30:
            raise ValueError("Firebase ID token has expired")
        if int(decoded.get("iat", 0)) > now + 300:
            raise ValueError("Firebase ID token issued in the future")
        if decoded.get("aud") != project_id:
            raise ValueError("Invalid token audience")
        if decoded.get("iss") != f"https://securetoken.google.com/{project_id}":
            raise ValueError("Invalid token issuer")
        if not decoded.get("sub"):
            raise ValueError("Empty token subject")

    decoded["uid"] = decoded.get("uid") or decoded.get("user_id") or decoded.get("sub")
    return decoded


def decode_bearer_token(token: str) -> Dict[str, Any]:
    """Decodes and validates either a first-party HS256 Email JWT or a Firebase RS256 ID token."""
    cleaned = (token or "").strip()
    if not cleaned:
        raise ValueError("Missing bearer token")

    parts = cleaned.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed JWT header") from exc

    if not isinstance(header, dict):
        raise ValueError("Malformed JWT header object")

    alg = header.get("alg")
    if alg == "HS256":
        return _verify_email_jwt(cleaned)
    if alg != "RS256":
        raise ValueError("Unsupported JWT algorithm")

    try:
        import firebase_admin
        from firebase_admin import auth as firebase_auth

        if firebase_admin._apps:
            decoded = firebase_auth.verify_id_token(cleaned)
            decoded["uid"] = decoded.get("uid") or decoded.get("user_id") or decoded.get("sub")
            return decoded
    except ImportError:
        pass

    return _verify_via_google_x509(cleaned)


def verify_auth_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict[str, Any]:
    """
    FastAPI HTTPBearer dependency returning 401 Unauthorized (never 422) on missing or invalid tokens.
    """
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        return decode_bearer_token(credentials.credentials)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def optional_auth_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Optional[Dict[str, Any]]:
    """Optional Bearer auth for public/edge-cached endpoints such as GET /api/v1/task/today."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        return None
    try:
        return decode_bearer_token(credentials.credentials)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )


verify_firebase_token = verify_auth_token
