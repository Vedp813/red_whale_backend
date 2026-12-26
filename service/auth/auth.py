import base64
import json
import os
import subprocess
import tempfile
import time
from typing import Any, Dict

from fastapi import Header, HTTPException, status

GOOGLE_CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
)
_cached_certs: Dict[str, str] = {}
_cached_certs_expiry: float = 0.0


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _fetch_google_cert_pem(kid: str) -> str:
    global _cached_certs, _cached_certs_expiry
    import httpx

    now = time.monotonic()
    if not _cached_certs or now >= _cached_certs_expiry or kid not in _cached_certs:
        resp = httpx.get(GOOGLE_CERTS_URL, timeout=10.0)
        resp.raise_for_status()
        _cached_certs = resp.json()
        _cached_certs_expiry = now + 3600.0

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
    if header.get("alg") != "RS256":
        raise ValueError(f"Unexpected JWT alg: {header.get('alg')}")
    kid = header.get("kid")
    if not kid:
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


def verify_firebase_token(
    authorization: str = Header(..., alias="Authorization"),
) -> Dict[str, Any]:
    """
    Verify the Firebase ID token passed in the Authorization header ('Bearer <token>').
    Uses firebase_admin on Render; falls back to Google x509 public-cert verification locally.
    """
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization header format. Expected 'Bearer <token>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization.split(" ", 1)[1].strip()

    try:
        import firebase_admin
        from firebase_admin import auth as firebase_auth

        if firebase_admin._apps:
            return firebase_auth.verify_id_token(token)
    except ImportError:
        pass
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired Firebase ID token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        return _verify_via_google_x509(token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not validate Firebase credentials: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
