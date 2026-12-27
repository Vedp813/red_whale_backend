"""
Initialises Firebase Admin SDK when installed (for ID token verification & optional Firebase Storage).
If firebase_admin is not installed in a lightweight dev venv, service/auth/auth.py transparently
verifies Firebase ID tokens directly against Google's public x509 certificates via PyJWT.
"""

import base64
import json
import os
from pathlib import Path

from config.log.logger import logger


def _load_credential_dict_from_env(raw_value: str) -> dict:
    cleaned = raw_value.strip().strip('"').strip("'")
    if cleaned.startswith("{"):
        return json.loads(cleaned)
    # Add base64 padding if stripped during copy-paste
    padded = cleaned + ("=" * (-len(cleaned) % 4))
    decoded = base64.b64decode(padded).decode("utf-8")
    return json.loads(decoded)


def initialise_firebase() -> None:
    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        logger.info(
            "firebase_admin not installed — using PyJWT + Google x509 public-cert verifier for Firebase tokens."
        )
        return

    if firebase_admin._apps:
        return

    storage_bucket = os.getenv(
        "FIREBASE_STORAGE_BUCKET",
        "redwhale-backend.firebasestorage.app",
    )
    options = {"storageBucket": storage_bucket} if storage_bucket else None

    env_json = os.getenv("FIREBASE_CREDENTIALS_JSON", "").strip()
    if env_json:
        try:
            cred_dict = _load_credential_dict_from_env(env_json)
            if "private_key" in cred_dict and "\\n" in cred_dict["private_key"]:
                cred_dict["private_key"] = cred_dict["private_key"].replace("\\n", "\n")
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred, options=options)
            logger.info("Firebase Admin initialized from FIREBASE_CREDENTIALS_JSON env var.")
            return
        except Exception as exc:
            logger.warning(
                f"Could not parse FIREBASE_CREDENTIALS_JSON ({exc}); "
                "falling back to Google x509 public-cert token verification."
            )
            return

    custom_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "").strip()
    cred_path = Path(custom_path) if custom_path else (Path(__file__).parent / "firebase_credentials.json")
    if cred_path.exists():
        cred = credentials.Certificate(str(cred_path))
        firebase_admin.initialize_app(cred, options=options)
        logger.info(f"Firebase Admin initialized from {cred_path.name}.")
        return

    logger.info(
        "No FIREBASE_CREDENTIALS_JSON found — Firebase tokens will be verified via Google x509 public certs."
    )
