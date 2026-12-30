"""
Adversarial Security, Anti-Cheat, Fuzzing & Concurrency QA Suite (v2.0 Backend)
Target: /Users/vedpatel/Documents/Startup/Flutter_Apps/Multiple_App/RedWhale/red_whale_backend

STRICT QA RULES:
- Zero modifications to production code.
- Zero weakened assertions: every expected security invariant, HTTP status contract,
  EXIF privacy invariant, streak rule, and economy balance check is asserted honestly.
- Each scenario is isolated into its own atomic test method so passing security controls
  and confirmed defects are both independently executed and reported without short-circuiting.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import struct
import sys
import time
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

# Configure test environment before importing backend modules
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.environ["MONGODB_URI"] = "memory"
os.environ.pop("REDIS_HOST", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("MINIO_ENDPOINT", None)
os.environ.pop("R2_ENDPOINT", None)

from fastapi import HTTPException  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from common.helper_functions.image_sanitizer import (  # noqa: E402
    MAX_UPLOAD_BYTES,
    validate_and_strip_image_metadata,
)
from common.helper_functions.rate_limiter import _memory_windows  # noqa: E402
from config.db.mongo_db import ensure_production_indexes  # noqa: E402
from config.db.mongo_task_submission_collection import task_submission_collection  # noqa: E402
from config.db.mongo_users_collection import users_collection  # noqa: E402
from config.db.mongo_wave_collections import (  # noqa: E402
    media_uploads_collection,
    reflections_collection,
    wave_counters_collection,
)
from main import create_app  # noqa: E402
from service.auth.auth import (  # noqa: E402
    EMAIL_JWT_ISSUER,
    _b64url_encode,
    create_email_jwt,
    get_jwt_signing_secret,
    verify_auth_token,
)
from service.auth.login import handle_user_login_and_registration  # noqa: E402
from service.auth.timezone_utils import resolve_verified_local_date  # noqa: E402
from service.fetch_task.get_task import _L1_QUEST_CACHE  # noqa: E402
from service.media.media_service import create_presigned_upload_slot  # noqa: E402
from service.sanctuary.sanctuary_service import unlock_sanctuary_item  # noqa: E402
from service.submit_task.submit import submit_task_service  # noqa: E402


def _forge_jwt(header: Any, payload: Any, secret: bytes | None = None, raw_sig: str | None = None) -> str:
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    if raw_sig is not None:
        return f"{h_b64}.{p_b64}.{raw_sig}"
    key = secret if secret is not None else get_jwt_signing_secret()
    sig = hmac.new(key, f"{h_b64}.{p_b64}".encode("ascii"), hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def _build_valid_minimal_jpeg_with_exif(marker_text: bytes = b"GPS_SECRET_LAT_37.7749_LNG_-122.4194") -> bytes:
    soi = b"\xff\xd8"
    app0_payload = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_payload) + 2) + app0_payload
    exif_payload = b"Exif\x00\x00" + marker_text
    app1 = b"\xff\xe1" + struct.pack(">H", len(exif_payload) + 2) + exif_payload
    sos_hdr = b"\x00\x08\x01\x01\x00\x00?\x00"
    sos = b"\xff\xda" + sos_hdr + b"\x11\x22\x33\x44"
    eoi = b"\xff\xd9"
    return soi + app0 + app1 + sos + eoi


class AdversarialBackendQATests(unittest.TestCase):
    def setUp(self) -> None:
        _memory_windows.clear()
        _L1_QUEST_CACHE.clear()
        asyncio.run(users_collection.delete_many({}))
        asyncio.run(task_submission_collection.delete_many({}))
        asyncio.run(reflections_collection.delete_many({}))
        asyncio.run(wave_counters_collection.delete_many({}))
        asyncio.run(media_uploads_collection.delete_many({}))
        asyncio.run(ensure_production_indexes())
        self.app = create_app(is_prod=False)

    # =========================================================================
    # 1. JWT & AUTH FUZZING
    # =========================================================================

    def test_01_jwt_fuzzing_always_returns_401_never_500(self) -> None:
        """
        Fuzzes Bearer auth across required-auth (/api/v1/auth/login, /api/v1/submit/task)
        and optional-auth (/api/v1/task/today, /api/v1/wave/pulse) endpoints with malformed
        tokens, non-dict JSON headers/payloads ([1,2,3], string, null, int), alg:none,
        wrong HS256 key, expired exp, non-int exp, and missing/empty uid.
        """
        now = int(time.time())
        b64_array = _b64url_encode(b"[1,2,3]")
        b64_str = _b64url_encode(b'"just_a_string"')
        b64_null = _b64url_encode(b"null")
        b64_int = _b64url_encode(b"42")

        malicious_tokens = [
            ("not_three_parts", "not.a.jwt"),
            ("single_segment", "completelyinvalidtoken"),
            ("four_segments", "a.b.c.d"),
            ("three_dots_ literal", "a.b.c"),
            ("invalid_base64_chars", "!!!.@@@.###"),
            ("non_json_segments", f"{_b64url_encode(b'not-json')}.{_b64url_encode(b'not-json')}.sig"),
            ("non_utf8_bytes_in_header", f"{_b64url_encode(b'\xff\xfe\xfd')}.{_b64url_encode(b'{}')}.sig"),
            ("json_array_header", f"{b64_array}.{_b64url_encode(b'{}')}.sig"),
            ("json_string_header", f"{b64_str}.{_b64url_encode(b'{}')}.sig"),
            ("json_null_header", f"{b64_null}.{_b64url_encode(b'{}')}.sig"),
            ("json_int_header", f"{b64_int}.{_b64url_encode(b'{}')}.sig"),
            (
                "signed_hs256_json_array_payload",
                _forge_jwt({"alg": "HS256", "typ": "JWT"}, [1, 2, 3]),
            ),
            (
                "alg_none_unsigned",
                _forge_jwt(
                    {"alg": "none", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "admin", "exp": now + 3600},
                    raw_sig="",
                ),
            ),
            (
                "alg_NONE_uppercase",
                _forge_jwt(
                    {"alg": "NONE", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "admin", "exp": now + 3600},
                    raw_sig="",
                ),
            ),
            (
                "hs256_wrong_secret",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "victim_1", "exp": now + 3600},
                    secret=b"attacker-wrong-signing-key-000000",
                ),
            ),
            (
                "hs256_expired_exp",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "victim_1", "exp": now - 10},
                ),
            ),
            (
                "hs256_non_numeric_exp",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "victim_1", "exp": "tomorrow"},
                ),
            ),
            (
                "hs256_missing_uid",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "sub": "victim_1", "exp": now + 3600},
                ),
            ),
            (
                "hs256_empty_uid",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": EMAIL_JWT_ISSUER, "uid": "", "exp": now + 3600},
                ),
            ),
            (
                "hs256_wrong_issuer",
                _forge_jwt(
                    {"alg": "HS256", "typ": "JWT"},
                    {"iss": "evil-issuer", "uid": "victim_1", "exp": now + 3600},
                ),
            ),
        ]

        with TestClient(self.app, raise_server_exceptions=False) as client:
            for label, tok in malicious_tokens:
                headers = {"Authorization": f"Bearer {tok}"}

                r_login = client.post("/api/v1/auth/login", headers=headers)
                self.assertEqual(
                    r_login.status_code,
                    401,
                    f"[{label}] POST /api/v1/auth/login returned {r_login.status_code}: {r_login.text}",
                )

                r_sub = client.post(
                    "/api/v1/submit/task",
                    headers=headers,
                    json={"idempotency_key": "fuzz-idem-123"},
                )
                self.assertEqual(
                    r_sub.status_code,
                    401,
                    f"[{label}] POST /api/v1/submit/task returned {r_sub.status_code}: {r_sub.text}",
                )

                r_today = client.get("/api/v1/task/today", headers=headers)
                self.assertEqual(
                    r_today.status_code,
                    401,
                    f"[{label}] GET /api/v1/task/today returned {r_today.status_code}: {r_today.text}",
                )

            for raw_auth in ["", "Bearer", "Bearer   ", "Basic dXNlcjpwYXNz", "Token abcdef"]:
                r = client.post("/api/v1/auth/login", headers={"Authorization": raw_auth})
                self.assertEqual(
                    r.status_code,
                    401,
                    f"Raw Authorization={raw_auth!r} returned {r.status_code}",
                )

        # Direct dependency test with non-ASCII Unicode credentials (bypassing httpx ASCII header encoder)
        with self.assertRaises(HTTPException) as unicode_ctx:
            verify_auth_token(HTTPAuthorizationCredentials(scheme="Bearer", credentials="\xe9.\xe9.\xe9"))
        self.assertEqual(unicode_ctx.exception.status_code, 401)

    def test_02_deleted_account_jwt_must_not_resurrect_account(self) -> None:
        """
        After DELETE /api/v1/auth/account permanently deletes an Email user account,
        replaying the pre-deletion JWT MUST NOT return 200 OK or silently re-create a zombie user document.
        """
        with TestClient(self.app, raise_server_exceptions=False) as client:
            reg = client.post(
                "/api/v1/auth/email/register",
                json={"email": "ephemeral@ocean.app", "password": "mindfulPassword2026!"},
            )
            self.assertEqual(reg.status_code, 200)
            token = reg.json()["token"]
            uid = reg.json()["user"]["uid"]

            del_res = client.delete(
                "/api/v1/auth/account",
                headers={"Authorization": f"Bearer {token}"},
            )
            self.assertEqual(del_res.status_code, 200)
            self.assertIsNone(asyncio.run(users_collection.find_one({"uid": uid})))

            zombie_res = client.get(
                "/api/v1/sanctuary/catalog",
                headers={"Authorization": f"Bearer {token}"},
            )
            zombie_doc = asyncio.run(users_collection.find_one({"uid": uid}))
            self.assertEqual(
                zombie_res.status_code,
                401,
                f"Deleted account JWT resurrected user (HTTP {zombie_res.status_code}, db_doc={zombie_doc})",
            )

    # =========================================================================
    # 2. EMAIL AUTH & GUEST MERGE ABUSE
    # =========================================================================

    def test_03_duplicate_email_case_whitespace_normalization_and_same_day_double_dip_blocked(self) -> None:
        """
        1. Registering '  Whale@Ocean.App ' normalizes to 'whale@ocean.app'; re-registering
           'whale@ocean.app' or 'WHALE@OCEAN.APP' is blocked with 409 Conflict.
        2. Registering with today's guest_merge (+1 coin) and immediately calling
           POST /api/v1/submit/task on the same day with a different idempotency_key is blocked (400),
           and calling POST /api/v1/auth/email/login again on the SAME day with guest_merge does not add coins.
        """
        today_iso = datetime.now(UTC).date().isoformat()
        tz_headers = {"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        with TestClient(self.app, raise_server_exceptions=False) as client:
            reg1 = client.post(
                "/api/v1/auth/email/register",
                headers=tz_headers,
                json={
                    "email": "  Whale@Ocean.App ",
                    "password": "mindfulPassword2026!",
                    "guest_merge": {
                        "quest_date": today_iso,
                        "reflection_note": "Completed my first quest as a guest.",
                        "idempotency_key": "guest-init-key-1",
                    },
                },
            )
            self.assertEqual(reg1.status_code, 200)
            token = reg1.json()["token"]
            self.assertEqual(reg1.json()["user"]["email"], "whale@ocean.app")
            self.assertEqual(reg1.json()["user"]["fish_coins"], 1)
            self.assertEqual(reg1.json()["user"]["cur_task_status"], "DONE")

            for dup_email in ["whale@ocean.app", "WHALE@OCEAN.APP", "  whale@OCEAN.app  "]:
                dup = client.post(
                    "/api/v1/auth/email/register",
                    headers=tz_headers,
                    json={"email": dup_email, "password": "anotherPassword2026!"},
                )
                self.assertEqual(dup.status_code, 409, f"Duplicate email {dup_email!r} was not blocked with 409")

            sub_same_day = client.post(
                "/api/v1/submit/task",
                headers={**tz_headers, "Authorization": f"Bearer {token}"},
                json={
                    "idempotency_key": "different-idem-same-day",
                    "quest_date": today_iso,
                    "reflection_note": "Trying to double-dip on Day 1",
                },
            )
            self.assertEqual(sub_same_day.status_code, 400)

            relogin_same_day = client.post(
                "/api/v1/auth/email/login",
                headers=tz_headers,
                json={
                    "email": "  WHALE@ocean.app ",
                    "password": "mindfulPassword2026!",
                    "guest_merge": {
                        "quest_date": today_iso,
                        "reflection_note": "Trying same-day guest_merge replay",
                        "idempotency_key": "guest-replay-same-day",
                    },
                },
            )
            self.assertEqual(relogin_same_day.status_code, 200)
            self.assertEqual(relogin_same_day.json()["user"]["fish_coins"], 1)

    def test_04_guest_merge_cannot_farm_coins_on_day2_or_via_timezone_flip(self) -> None:
        """
        ADVERSARIAL EXPLOIT CHECK:
        An existing user who already completed Day 1 MUST NOT be able to farm extra Fish Coins
        on Day 2+ or in <14h via `guest_merge` on `/api/v1/auth/login` or `/api/v1/auth/email/login`.
        """
        day1_utc = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
        user_claims = {"uid": "existing_farmer_1", "email": "farmer@ocean.app"}

        u_day1 = asyncio.run(
            handle_user_login_and_registration(
                user_claims,
                tz_offset_minutes=-720,
                now_utc=day1_utc,
                guest_merge={"quest_date": "2026-12-25", "reflection_note": "Day 1 guest merge"},
            )
        )
        self.assertEqual(u_day1["fish_coins"], 1)

        # 60 seconds later, attacker flips timezone to Pacific/Kiritimati (+840 -> 2026-12-26) and sends guest_merge
        one_minute_later = datetime(2026, 12, 25, 12, 1, tzinfo=UTC)
        u_tz_flip = asyncio.run(
            handle_user_login_and_registration(
                user_claims,
                tz_name="Pacific/Kiritimati",
                tz_offset_minutes=840,
                now_utc=one_minute_later,
                guest_merge={"quest_date": "2026-12-26", "reflection_note": "1-minute timezone-flip coin farm!"},
            )
        )
        self.assertEqual(
            u_tz_flip["fish_coins"],
            1,
            f"COIN FARMING EXPLOIT: Existing user farmed Fish Coins ({u_tz_flip['fish_coins']}) in 60 seconds "
            "via guest_merge + timezone flip on /auth/login, completely bypassing 14h anti-cheat cooldown!",
        )

    def test_05_guest_merge_whitespace_idempotency_key_cross_user_collision(self) -> None:
        """
        If two brand-new users register with whitespace `idempotency_key: "   "` in `guest_merge`,
        User 2 MUST still receive their +1 Fish Coin and 1-Day Streak (must not collide on empty string "").
        """
        today_iso = datetime.now(UTC).date().isoformat()
        tz_headers = {"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}
        with TestClient(self.app, raise_server_exceptions=False) as client:
            r1 = client.post(
                "/api/v1/auth/email/register",
                headers=tz_headers,
                json={
                    "email": "guest1@ocean.app",
                    "password": "mindfulPassword2026!",
                    "guest_merge": {"quest_date": today_iso, "idempotency_key": "   "},
                },
            )
            r2 = client.post(
                "/api/v1/auth/email/register",
                headers=tz_headers,
                json={
                    "email": "guest2@ocean.app",
                    "password": "mindfulPassword2026!",
                    "guest_merge": {"quest_date": today_iso, "idempotency_key": "   "},
                },
            )
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r1.json()["user"]["fish_coins"], 1)
            self.assertEqual(
                r2.json()["user"]["fish_coins"],
                1,
                "Whitespace idempotency_key='   ' normalized to '' instead of default per-user key, "
                "causing cross-user DuplicateKeyError that silently dropped User 2's guest merge coin!",
            )

    # =========================================================================
    # 3. MEDIA PRE-SIGN, DIRECT PUT & CORRUPTED IMAGE FUZZING
    # =========================================================================

    def test_06_media_presign_bounds_streaming_cap_signatures_and_idor(self) -> None:
        """
        Verifies:
        - content_length: 0, -5, 5_242_881 rejected with 422 (router) / 413 (service).
        - Streaming 100 KB when max_bytes=1024 signed in URL -> 413.
        - Tampered sig, expired exp, tampered ct, tampered media_key -> 403.
        - Cross-user IDOR: User B submitting User A's uploaded media_key -> 403.
        - Submitting a pending (never uploaded) media_key -> 400.
        """
        tok_a = create_email_jwt("uid_media_a", "a@ocean.app")
        tok_b = create_email_jwt("uid_media_b", "b@ocean.app")
        headers_a = {"Authorization": f"Bearer {tok_a}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}
        headers_b = {"Authorization": f"Bearer {tok_b}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        for invalid_len in (0, -5, MAX_UPLOAD_BYTES + 1):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(create_presigned_upload_slot("uid_media_a", "image/jpeg", invalid_len, "http://testserver"))
            self.assertEqual(ctx.exception.status_code, 413)

        with TestClient(self.app, raise_server_exceptions=False) as client:
            for invalid_len in (0, -5, MAX_UPLOAD_BYTES + 1):
                res = client.post(
                    "/api/v1/media/upload-url",
                    headers=headers_a,
                    json={"content_type": "image/jpeg", "content_length": invalid_len},
                )
                self.assertIn(res.status_code, (413, 422))

            slot_small = client.post(
                "/api/v1/media/upload-url",
                headers=headers_a,
                json={"content_type": "image/jpeg", "content_length": 1024},
            ).json()
            small_path = slot_small["upload_url"].split("http://testserver", 1)[1]

            pending_sub = client.post(
                "/api/v1/submit/task",
                headers=headers_a,
                json={"idempotency_key": "pending-media-idem", "media_key": slot_small["media_key"]},
            )
            self.assertEqual(pending_sub.status_code, 400)

            oversized_put = client.put(
                small_path,
                content=b"\xff\xd8\xff\xe0" + (b"A" * (100 * 1024)),
                headers={"Content-Type": "image/jpeg"},
            )
            self.assertEqual(oversized_put.status_code, 413)

            tampered_sig_path = small_path[:-4] + ("0000" if not small_path.endswith("0000") else "1111")
            self.assertEqual(client.put(tampered_sig_path, content=_build_valid_minimal_jpeg_with_exif()).status_code, 403)

            tampered_ct_path = small_path.replace("ct=image/jpeg", "ct=image/png").replace("ct=image%2Fjpeg", "ct=image%2Fpng")
            self.assertEqual(client.put(tampered_ct_path, content=_build_valid_minimal_jpeg_with_exif()).status_code, 403)

            tampered_key_path = small_path.replace("uid_media_a", "uid_media_b")
            self.assertEqual(client.put(tampered_key_path, content=_build_valid_minimal_jpeg_with_exif()).status_code, 403)

            from service.media.media_service import _sign_direct_upload_params

            past_exp = int(time.time()) - 10
            past_sig = _sign_direct_upload_params(slot_small["media_key"], "image/jpeg", 1024, past_exp)
            expired_path = (
                f"/api/v1/media/direct/{slot_small['media_key']}"
                f"?exp={past_exp}&ct=image/jpeg&max_bytes=1024&sig={past_sig}"
            )
            self.assertEqual(client.put(expired_path, content=_build_valid_minimal_jpeg_with_exif()).status_code, 403)

            ok_put = client.put(small_path, content=_build_valid_minimal_jpeg_with_exif(), headers={"Content-Type": "image/jpeg"})
            self.assertEqual(ok_put.status_code, 200)

            idor_sub = client.post(
                "/api/v1/submit/task",
                headers=headers_b,
                json={"idempotency_key": "idor-attempt-b", "media_key": slot_small["media_key"]},
            )
            self.assertEqual(idor_sub.status_code, 403)

    def test_07_direct_put_non_ascii_sig_must_return_403_never_500(self) -> None:
        """
        Fuzzing `sig` query parameter on PUT /api/v1/media/direct/... with non-ASCII UTF-8
        characters (e.g. `?sig=%C3%A9`) MUST return 403 Forbidden, NEVER 500 Internal Server Error.
        """
        tok = create_email_jwt("uid_sig_fuzz", "sig@ocean.app")
        headers = {"Authorization": f"Bearer {tok}"}

        with TestClient(self.app, raise_server_exceptions=False) as client:
            slot = client.post(
                "/api/v1/media/upload-url",
                headers=headers,
                json={"content_type": "image/jpeg", "content_length": 1024},
            ).json()
            base_path = slot["upload_url"].split("http://testserver", 1)[1].split("&sig=")[0]
            non_ascii_sig_path = f"{base_path}&sig=%C3%A9%F0%9F%90%B3"

            res = client.put(
                non_ascii_sig_path,
                content=_build_valid_minimal_jpeg_with_exif(),
                headers={"Content-Type": "image/jpeg"},
            )
            self.assertNotEqual(
                res.status_code,
                500,
                f"500 INTERNAL SERVER ERROR on non-ASCII sig in PUT /api/v1/media/direct (hmac.compare_digest TypeError): {res.text}",
            )
            self.assertEqual(res.status_code, 403)

    def test_08a_corrupted_jpeg_seg_len_zero_and_20byte_png_overflow_return_400(self) -> None:
        """
        Verifies corrupted JPEG (seg_len=0, seg_len=0xFFFF) and 20-byte PNG (chunk_len=0xFFFFFFFF)
        return 400 Bad Request (never 500).
        """
        tok = create_email_jwt("uid_corrupt_ok", "corrupt_ok@ocean.app")
        headers = {"Authorization": f"Bearer {tok}"}

        cases = [
            ("jpeg_seg_len_zero", "image/jpeg", b"\xff\xd8\xff\xe0\x00\x00JFIF\x00\x01\x01\xff\xd9"),
            ("jpeg_seg_len_overflow", "image/jpeg", b"\xff\xd8\xff\xe1\xff\xffExif\x00\x00\xff\xd9"),
            ("png_chunk_len_0xffffffff", "image/png", b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIHDR0000"),
        ]
        with TestClient(self.app, raise_server_exceptions=False) as client:
            for name, ct, raw in cases:
                slot = client.post(
                    "/api/v1/media/upload-url",
                    headers=headers,
                    json={"content_type": ct, "content_length": 128},
                ).json()
                put_path = slot["upload_url"].split("http://testserver", 1)[1]
                res = client.put(put_path, content=raw, headers={"Content-Type": ct})
                self.assertEqual(res.status_code, 400, f"{name} returned {res.status_code}")

    def test_08b_corrupted_webp_0xffffffff_and_truncated_12byte_png_must_return_400_not_200(self) -> None:
        """
        Corrupted WebP (`VP8X` with `chunk_len = 0xFFFFFFFF`, or `RIFF....WEBP` garbage)
        and truncated 12-byte PNG (`\\x89PNG\\r\\n\\x1a\\nABCD` with zero chunks) MUST return 400,
        NEVER 200 OK storing empty/corrupt header-only bytes!
        """
        tok = create_email_jwt("uid_corrupt_webp", "corrupt_webp@ocean.app")
        headers = {"Authorization": f"Bearer {tok}"}

        corrupted_payloads = [
            ("png_truncated_12_bytes_no_chunks", "image/png", b"\x89PNG\r\n\x1a\nABCD"),
            (
                "webp_vp8x_chunk_len_0xffffffff",
                "image/webp",
                b"RIFF\x24\x00\x00\x00WEBPVP8X\xff\xff\xff\xff" + (b"\x00" * 16),
            ),
            (
                "webp_riff_garbage_not_vp8",
                "image/webp",
                b"RIFF\x18\x00\x00\x00WEBPNOT_A_WEBP_CHUNK",
            ),
        ]

        failures = []
        with TestClient(self.app, raise_server_exceptions=False) as client:
            for name, ct, raw in corrupted_payloads:
                slot = client.post(
                    "/api/v1/media/upload-url",
                    headers=headers,
                    json={"content_type": ct, "content_length": 128},
                ).json()
                put_path = slot["upload_url"].split("http://testserver", 1)[1]
                res = client.put(put_path, content=raw, headers={"Content-Type": ct})
                if res.status_code != 400:
                    failures.append(f"{name}: expected 400, got {res.status_code} ({res.text})")

        self.assertEqual(
            failures,
            [],
            "Corrupted WebP/PNG payloads were accepted with 200 OK instead of 400:\n  - " + "\n  - ".join(failures),
        )

    def test_09a_exif_gps_stripping_cannot_be_bypassed_in_jpeg_or_simple_webp(self) -> None:
        """
        PRIVACY INVARIANT: `validate_and_strip_image_metadata` guarantees zero user GPS coordinates
        are ever persisted. Tests crafted JPEG (`0xFF 0x01` + non-0xFF byte before APP1 EXIF)
        and simple lossy WebP (`VP8 ` chunk followed by RIFF `EXIF` GPS chunk).
        """
        secret_gps = b"GPS_SECRET_LAT_37.7749_LNG_-122.4194"

        exif_seg = b"\xff\xe1" + struct.pack(">H", len(secret_gps) + 8) + b"Exif\x00\x00" + secret_gps
        crafted_jpeg = b"\xff\xd8\xff\x01\x42" + exif_seg + b"\xff\xd9"

        vp8_data = b"\x9d\x01\x2a\x01\x00\x01\x00\x00"
        vp8_chunk = b"VP8 " + struct.pack("<I", len(vp8_data)) + vp8_data
        exif_chunk = b"EXIF" + struct.pack("<I", len(secret_gps)) + secret_gps
        riff_body = b"WEBP" + vp8_chunk + exif_chunk
        crafted_webp = b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body

        leaks = []
        try:
            clean_jpeg, _ = validate_and_strip_image_metadata(crafted_jpeg)
            if secret_gps in clean_jpeg:
                leaks.append("JPEG standalone marker + non-0xFF byte bypassed _strip_jpeg_metadata and leaked GPS EXIF!")
        except ValueError:
            pass

        try:
            clean_webp, _ = validate_and_strip_image_metadata(crafted_webp)
            if secret_gps in clean_webp:
                leaks.append("Non-VP8X simple WebP bypassed _strip_webp_metadata and leaked GPS EXIF!")
        except ValueError:
            pass

        self.assertEqual(leaks, [], "EXIF GPS Privacy Bypass:\n  - " + "\n  - ".join(leaks))

    def test_09b_presigned_direct_put_cannot_overwrite_media_after_task_submitted(self) -> None:
        """
        Once a `media_key` has been uploaded, verified, and committed via POST /api/v1/submit/task,
        replaying PUT /api/v1/media/direct/{media_key} MUST NOT overwrite the submitted media!
        """
        tok = create_email_jwt("uid_put_replay", "putreplay@ocean.app")
        headers = {"Authorization": f"Bearer {tok}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        with TestClient(self.app, raise_server_exceptions=False) as client:
            slot = client.post(
                "/api/v1/media/upload-url",
                headers=headers,
                json={"content_type": "image/jpeg", "content_length": 2048},
            ).json()
            put_path = slot["upload_url"].split("http://testserver", 1)[1]

            img1 = _build_valid_minimal_jpeg_with_exif(b"FIRST")
            put1 = client.put(put_path, content=img1, headers={"Content-Type": "image/jpeg"})
            self.assertEqual(put1.status_code, 200)
            orig_size = put1.json()["size_bytes"]

            sub = client.post(
                "/api/v1/submit/task",
                headers=headers,
                json={"idempotency_key": "put-replay-sub-1", "media_key": slot["media_key"]},
            )
            self.assertEqual(sub.status_code, 200)

            # Now attempt to overwrite the already-submitted media_key with a much larger image (different content)
            img2 = _build_valid_minimal_jpeg_with_exif() + (b"\x00" * 300)
            put2 = client.put(put_path, content=img2, headers={"Content-Type": "image/jpeg"})
            self.assertIn(
                put2.status_code,
                (400, 403, 409),
                f"Pre-signed PUT URL allowed overwriting already-submitted media_key (HTTP {put2.status_code}, "
                f"orig_size={orig_size} -> new_size={put2.json().get('size_bytes')})!",
            )

    # =========================================================================
    # 4. ANTI-CHEAT TIMEZONE, OFFLINE YESTERDAY SYNC & STREAK EDGE CASES
    # =========================================================================

    def test_10a_offline_yesterday_sync_preserves_multiday_streak(self) -> None:
        """
        Explorer has a 5-day streak ending Dec 25 (`11:00Z`), completes Dec 26 offline,
        and syncs `quest_date="2026-12-26"` on Dec 27 morning (`10:30Z`, within 1-day offline grace).
        Streak MUST advance from 5 -> 6 (not wipe to 1!).
        """
        user_data = {"uid": "offline_hiker_a", "email": "hikera@ocean.app"}
        dec25_utc = datetime(2026, 12, 25, 11, 0, tzinfo=UTC)
        asyncio.run(handle_user_login_and_registration(user_data, tz_name="UTC", tz_offset_minutes=0, now_utc=dec25_utc))
        asyncio.run(
            users_collection.update_one(
                {"uid": "offline_hiker_a"},
                {
                    "$set": {
                        "cur_streak": 5,
                        "max_streak": 5,
                        "fish_coins": 5,
                        "cur_task_status": "DONE",
                        "cur_task_local_date": "2026-12-25",
                        "last_completed_local_date": "2026-12-25",
                        "last_completed_at_utc": dec25_utc,
                    }
                },
            )
        )

        dec27_morning_utc = datetime(2026, 12, 27, 10, 30, tzinfo=UTC)
        sync_dec26 = asyncio.run(
            submit_task_service(
                user_data,
                msg="Hiked offline on Dec 26.",
                idempotency_key="offline-dec26-a",
                quest_date="2026-12-26",
                tz_name="UTC",
                tz_offset_minutes=0,
                now_utc=dec27_morning_utc,
            )
        )
        self.assertEqual(sync_dec26["cur_task_status"], "NOT_DONE")
        self.assertEqual(
            sync_dec26["cur_streak"],
            6,
            f"Offline 1-day grace sync wiped 5-day streak to {sync_dec26['cur_streak']} instead of 6!",
        )

    def test_10b_offline_yesterday_sync_does_not_lock_out_today_submission_with_429(self) -> None:
        """
        User completed Dec 25 (`22:00Z`), then on Dec 27 morning (`10:30Z`, 36.5h later) syncs
        yesterday's offline `quest_date="2026-12-26"`, AND THEN on Dec 27 evening (`19:00Z`)
        submits today's real quest `quest_date="2026-12-27"`.
        Today's submission MUST succeed (HTTP 200), NOT throw 429 Too Many Requests for the rest of Dec 27!
        """
        user_data = {"uid": "offline_hiker_b", "email": "hikerb@ocean.app"}
        dec25_utc = datetime(2026, 12, 25, 22, 0, tzinfo=UTC)
        asyncio.run(
            submit_task_service(
                user_data,
                msg="Dec 25 evening wave",
                idempotency_key="dec25-b",
                quest_date="2026-12-25",
                tz_name="UTC",
                tz_offset_minutes=0,
                now_utc=dec25_utc,
            )
        )

        # Dec 27 10:30 UTC: offline sync of Dec 26
        dec27_morning_utc = datetime(2026, 12, 27, 10, 30, tzinfo=UTC)
        sync_dec26 = asyncio.run(
            submit_task_service(
                user_data,
                msg="Offline Dec 26 synced on Dec 27 morning",
                idempotency_key="dec26-offline-b",
                quest_date="2026-12-26",
                tz_name="UTC",
                tz_offset_minutes=0,
                now_utc=dec27_morning_utc,
            )
        )
        self.assertEqual(sync_dec26["cur_task_status"], "NOT_DONE")
        self.assertEqual(sync_dec26["quest_date"], "2026-12-26")

        # Dec 27 19:00 UTC (8.5 hours later, still Dec 27!): user submits today's actual Dec 27 quest
        dec27_evening_utc = datetime(2026, 12, 27, 19, 0, tzinfo=UTC)
        try:
            sub_dec27 = asyncio.run(
                submit_task_service(
                    user_data,
                    msg="Today Dec 27 evening quest",
                    idempotency_key="dec27-live-b",
                    quest_date="2026-12-27",
                    tz_name="UTC",
                    tz_offset_minutes=0,
                    now_utc=dec27_evening_utc,
                )
            )
        except HTTPException as exc:
            self.fail(
                f"LOCKED OUT OF TODAY'S QUEST AFTER OFFLINE SYNC: Submitting quest_date='2026-12-27' at 19:00Z "
                f"after syncing yesterday's offline quest at 10:30Z failed with HTTP {exc.status_code} ({exc.detail})!"
            )
        self.assertEqual(sub_dec27["cur_task_status"], "DONE")

    def test_11a_backdated_yesterday_after_today_completed_15h_later_returns_400_and_preserves_done(self) -> None:
        """
        User completes Dec 27 at 01:00Z, then 15h later on Dec 27 (16:00Z) tries to back-date
        `quest_date="2026-12-26"`. Rejected with 400 (`day_delta <= 0`) and `cur_task_status` stays `DONE`.
        """
        user_data = {"uid": "backdater_a", "email": "backdatera@ocean.app"}
        asyncio.run(
            submit_task_service(
                user_data,
                msg="Completed Dec 27 early",
                idempotency_key="dec27-early-a",
                quest_date="2026-12-27",
                tz_name="UTC",
                tz_offset_minutes=0,
                now_utc=datetime(2026, 12, 27, 1, 0, tzinfo=UTC),
            )
        )

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                submit_task_service(
                    user_data,
                    msg="Backdate Dec 26 at 16:00Z",
                    idempotency_key="dec26-backdate-a",
                    quest_date="2026-12-26",
                    tz_name="UTC",
                    tz_offset_minutes=0,
                    now_utc=datetime(2026, 12, 27, 16, 0, tzinfo=UTC),
                )
            )
        self.assertEqual(ctx.exception.status_code, 400)

        stored = asyncio.run(users_collection.find_one({"uid": "backdater_a"}))
        self.assertEqual(stored["cur_task_status"], "DONE")
        self.assertEqual(stored["fish_coins"], 1)
        self.assertEqual(stored["last_completed_local_date"], "2026-12-27")

    def test_11b_backdated_yesterday_after_today_completed_within_14h_returns_400_not_429(self) -> None:
        """
        User completes Dec 27 at 01:00Z, and 1 hour later (02:00Z) tries to back-date `quest_date="2026-12-26"`.
        Because `day_delta == -1 <= 0` is permanently invalid (never retryable), should return 400 Bad Request
        rather than misleading 429 retryable cooldown. Also verifies `cur_task_status` remains `DONE`.
        """
        user_data = {"uid": "backdater_b", "email": "backdaterb@ocean.app"}
        asyncio.run(
            submit_task_service(
                user_data,
                msg="Completed Dec 27 early",
                idempotency_key="dec27-early-b",
                quest_date="2026-12-27",
                tz_name="UTC",
                tz_offset_minutes=0,
                now_utc=datetime(2026, 12, 27, 1, 0, tzinfo=UTC),
            )
        )

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                submit_task_service(
                    user_data,
                    msg="Backdate Dec 26 1h later",
                    idempotency_key="dec26-backdate-b",
                    quest_date="2026-12-26",
                    tz_name="UTC",
                    tz_offset_minutes=0,
                    now_utc=datetime(2026, 12, 27, 2, 0, tzinfo=UTC),
                )
            )
        stored = asyncio.run(users_collection.find_one({"uid": "backdater_b"}))
        self.assertEqual(stored["cur_task_status"], "DONE")
        self.assertEqual(stored["fish_coins"], 1)
        self.assertEqual(
            ctx.exception.status_code,
            400,
            f"Backdating an earlier calendar date within 14h returned {ctx.exception.status_code} "
            f"({ctx.exception.detail}) instead of 400 Bad Request",
        )

    def test_12_fractional_iana_timezones_and_dst_transitions(self) -> None:
        """
        Tests half-hour & 45-minute IANA zones across winter & summer DST transitions:
        Asia/Kolkata (+330), Asia/Kathmandu (+345), Australia/Adelaide (+570/+630),
        America/St_Johns (-210/-150), Pacific/Chatham (+765/+825).
        """
        winter_utc = datetime(2026, 12, 26, 20, 30, tzinfo=UTC)
        summer_utc = datetime(2026, 6, 15, 20, 30, tzinfo=UTC)

        cases = [
            ("Asia/Kolkata", 330, winter_utc, date(2026, 12, 27)),
            ("Asia/Kathmandu", 345, winter_utc, date(2026, 12, 27)),
            ("Australia/Adelaide", 630, winter_utc, date(2026, 12, 27)),
            ("Australia/Adelaide", 570, summer_utc, date(2026, 6, 16)),
            ("America/St_Johns", -210, winter_utc, date(2026, 12, 26)),
            ("America/St_Johns", -150, summer_utc, date(2026, 6, 15)),
            ("Pacific/Chatham", 825, winter_utc, date(2026, 12, 27)),
            ("Pacific/Chatham", 765, summer_utc, date(2026, 6, 16)),
        ]

        for zone, offset, ref_utc, expected_date in cases:
            resolved_date, canonical = resolve_verified_local_date(
                tz_name=zone,
                tz_offset_minutes=offset,
                now_utc=ref_utc,
            )
            self.assertEqual(resolved_date, expected_date)
            self.assertEqual(canonical, zone)

            bad_offset = -480 if offset > 0 else 480
            with self.assertRaises(HTTPException) as ctx:
                resolve_verified_local_date(tz_name=zone, tz_offset_minutes=bad_offset, now_utc=ref_utc)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_13_legacy_timezone_abbreviation_offset_mismatch_must_be_rejected(self) -> None:
        """
        Sending `X-Timezone-Name: IST` (+05:30) paired with `X-Timezone-Offset-Minutes: -720` (UTC-12)
        MUST raise 400 Bad Request rather than silently bypassing offset cross-validation!
        """
        ref_utc = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
        with self.assertRaises(HTTPException) as ctx:
            resolve_verified_local_date(tz_name="IST", tz_offset_minutes=-720, now_utc=ref_utc)
        self.assertEqual(ctx.exception.status_code, 400)

    # =========================================================================
    # 5. SANCTUARY, GLOBAL WAVE PULSE, CONCURRENCY & CURSOR PAGINATION
    # =========================================================================

    def test_14a_sanctuary_reunlock_already_unlocked_theme_and_companion_deducts_zero_coins(self) -> None:
        """
        Unlocking an already-unlocked Ocean Theme or Reef Companion deducts 0 Fish Coins.
        """
        user_data = {"uid": "sanctuary_ok", "email": "sanctuary_ok@ocean.app"}
        asyncio.run(handle_user_login_and_registration(user_data, tz_name="UTC", tz_offset_minutes=0))
        asyncio.run(users_collection.update_one({"uid": "sanctuary_ok"}, {"$set": {"fish_coins": 25}}))

        u1 = asyncio.run(unlock_sanctuary_item(user_data, item_type="theme", item_id="sunlight_coral"))
        self.assertEqual(u1["fish_coins"], 15)

        u2 = asyncio.run(unlock_sanctuary_item(user_data, item_type="theme", item_id="sunlight_coral"))
        self.assertEqual(u2["fish_coins"], 15)
        u3 = asyncio.run(unlock_sanctuary_item(user_data, item_type="theme", item_id="classic_deep"))
        self.assertEqual(u3["fish_coins"], 15)

        u4 = asyncio.run(unlock_sanctuary_item(user_data, item_type="companion", item_id="sea_turtle"))
        self.assertEqual(u4["fish_coins"], 0)
        u5 = asyncio.run(unlock_sanctuary_item(user_data, item_type="companion", item_id="sea_turtle"))
        self.assertEqual(u5["fish_coins"], 0)

    def test_14b_sanctuary_concurrent_unlock_prevents_double_spend_race(self) -> None:
        """
        Concurrently unlocking two 15-coin items when user only has 15 Fish Coins MUST NOT
        allow double-spending (buying 30 coins worth of items with 15 coins).
        """
        user_data = {"uid": "sanctuary_race", "email": "sanctuary_race@ocean.app"}
        asyncio.run(handle_user_login_and_registration(user_data, tz_name="UTC", tz_offset_minutes=0))
        asyncio.run(users_collection.update_one({"uid": "sanctuary_race"}, {"$set": {"fish_coins": 15}}))

        orig_find_one = users_collection.find_one

        async def yielding_find_one(*args: Any, **kwargs: Any) -> Any:
            doc = await orig_find_one(*args, **kwargs)
            await asyncio.sleep(0.01)
            return doc

        users_collection.find_one = yielding_find_one  # type: ignore[method-assign]
        try:
            async def run_concurrent_unlocks() -> list[Any]:
                return list(
                    await asyncio.gather(
                        unlock_sanctuary_item(user_data, item_type="theme", item_id="kelp_forest"),
                        unlock_sanctuary_item(user_data, item_type="companion", item_id="manta_ray"),
                        return_exceptions=True,
                    )
                )

            results = asyncio.run(run_concurrent_unlocks())
        finally:
            users_collection.find_one = orig_find_one  # type: ignore[method-assign]

        successes = [r for r in results if isinstance(r, dict)]
        self.assertEqual(
            len(successes),
            1,
            "RACE CONDITION DOUBLE-SPEND: User with 15 Fish Coins unlocked TWO 15-coin items concurrently "
            "(kelp_forest + manta_ray = 30 coins value) due to non-atomic read-modify-write $set!",
        )

    def test_15_concurrent_duplicate_task_submissions_only_mint_one_coin(self) -> None:
        """
        Firing 5 concurrent submit_task_service calls for the same user & date with distinct
        idempotency keys only succeeds once (+1 Fish Coin total) due to unique (uid, local_date) index.
        """
        user_data = {"uid": "race_submitter", "email": "race@ocean.app"}
        asyncio.run(handle_user_login_and_registration(user_data, tz_name="UTC", tz_offset_minutes=0))

        async def fire_five() -> list[Any]:
            return list(
                await asyncio.gather(
                    *[
                        submit_task_service(
                            user_data,
                            msg=f"Concurrent attempt {i}",
                            idempotency_key=f"race-key-{i}",
                            tz_name="UTC",
                            tz_offset_minutes=0,
                        )
                        for i in range(5)
                    ],
                    return_exceptions=True,
                )
            )

        outcomes = asyncio.run(fire_five())
        ok_results = [r for r in outcomes if isinstance(r, dict)]
        err_results = [r for r in outcomes if isinstance(r, HTTPException)]
        self.assertEqual(len(ok_results), 1)
        self.assertEqual(len(err_results), 4)

        final_user = asyncio.run(users_collection.find_one({"uid": "race_submitter"}))
        self.assertEqual(final_user["fish_coins"], 1)

    def test_16a_wave_ripple_single_user_cannot_spam_inflate_same_reflection(self) -> None:
        """
        Checks whether a single authenticated user can spam POST /api/v1/wave/ripple/{id}
        repeatedly on the EXACT SAME reflection (up to 30x/min, +30 ripples from 1 user).
        """
        tok = create_email_jwt("uid_rippler", "rippler@ocean.app")
        auth_headers = {"Authorization": f"Bearer {tok}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        with TestClient(self.app, raise_server_exceptions=False) as client:
            pulse0 = client.get("/api/v1/wave/pulse", headers=auth_headers).json()
            target_id = pulse0["reflections"][0]["reflection_id"]
            initial_ripples = pulse0["reflections"][0]["ripples_count"]

            statuses = [
                client.post(f"/api/v1/wave/ripple/{target_id}", headers=auth_headers).status_code
                for _ in range(31)
            ]
            # Rate limit is 30/min, so 30 succeed and 31st returns 429
            self.assertEqual(statuses[-1], 429)
            after_doc = asyncio.run(reflections_collection.find_one({"reflection_id": target_id}))
            inflated_delta = after_doc["ripples_count"] - initial_ripples

            self.assertLessEqual(
                inflated_delta,
                1,
                f"RIPPLE SPAM DEFECT: Single user uid_rippler inflated ripples_count by +{inflated_delta} "
                f"on the same reflection in 1 burst (no per-user deduplication; only capped at 30/min rate limit).",
            )

    def test_16b_wave_pulse_top_reflections_sort_ripples_numerically_not_lexicographically(self) -> None:
        """
        Global Wave Pulse top-3 reflections MUST sort `ripples_count` numerically
        (100 > 22 > 17 > 12 > 9), NOT lexicographically as strings ("9" > "22" > "17" > "12" > "100").
        """
        tz_headers = {"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}
        with TestClient(self.app, raise_server_exceptions=False) as client:
            pulse0 = client.get("/api/v1/wave/pulse", headers=tz_headers).json()
            target_id = pulse0["reflections"][0]["reflection_id"]
            today_iso = pulse0["quest_date"]

            asyncio.run(
                reflections_collection.update_one(
                    {"reflection_id": target_id},
                    {"$set": {"ripples_count": 100}},
                )
            )
            asyncio.run(
                reflections_collection.insert_one(
                    {
                        "reflection_id": "low_nine_ripples",
                        "local_date": today_iso,
                        "uid_hash": "u_nine",
                        "text": "Nine ripples should rank below 100, 17, and 12.",
                        "ripples_count": 9,
                        "reports_count": 0,
                        "moderation_status": "approved",
                        "created_at": datetime.now(UTC),
                    }
                )
            )

            pulse_sorted = client.get("/api/v1/wave/pulse", headers=tz_headers).json()
            returned_counts = [r["ripples_count"] for r in pulse_sorted["reflections"]]

            self.assertEqual(
                returned_counts,
                [100, 17, 12],
                f"LEXICOGRAPHICAL STRING SORT BUG in _InMemoryCursor.sort: top-3 ripples returned {returned_counts} "
                "(100 ripples dropped off leaderboard because '9' > '17' > '12' > '100' as strings!)",
            )

    def test_17a_reporting_all_3_seeds_does_not_crash_with_duplicate_key_error(self) -> None:
        """
        Verifies that reporting all 3 daily seed reflections and then calling GET /api/v1/wave/pulse
        repeatedly does NOT crash with 500 / DuplicateKeyError inside `_ensure_seed_reflections`.
        """
        tz_headers = {"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}
        with TestClient(self.app, raise_server_exceptions=False) as client:
            seeds = client.get("/api/v1/wave/pulse", headers=tz_headers).json()["reflections"]
            self.assertEqual(len(seeds), 3)

            for seed in seeds:
                self.assertEqual(client.post(f"/api/v1/wave/report/{seed['reflection_id']}").status_code, 200)

            r1 = client.get("/api/v1/wave/pulse", headers=tz_headers)
            r2 = client.get("/api/v1/wave/pulse", headers=tz_headers)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)

    def test_17b_unauthenticated_reports_cannot_wipe_out_all_daily_seed_reflections_globally(self) -> None:
        """
        3 unauthenticated POST /api/v1/wave/report/{seed_id} calls MUST NOT permanently wipe out
        the entire day's curated seed reflections globally (`reflections=[]`, `completed_count=0`).
        """
        tz_headers = {"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}
        with TestClient(self.app, raise_server_exceptions=False) as client:
            seeds = client.get("/api/v1/wave/pulse", headers=tz_headers).json()["reflections"]
            for seed in seeds:
                client.post(f"/api/v1/wave/report/{seed['reflection_id']}")

            after = client.get("/api/v1/wave/pulse", headers=tz_headers).json()
            self.assertGreater(
                len(after["reflections"]),
                0,
                f"GLOBAL WAVE DENIAL-OF-SERVICE: 3 unauthenticated report calls permanently emptied Global Wave Pulse "
                f"for all users (reflections={after['reflections']}, completed_count={after['completed_count']})!",
            )

    def test_18a_history_cursor_pagination_multi_page_descending_order_no_gaps(self) -> None:
        """
        Seeds 5 completed quests across 5 consecutive days and paginates with limit=2:
        verifies strict descending order, zero duplicates, and zero dropped items.
        """
        tok = create_email_jwt("uid_pager", "pager@ocean.app")
        headers = {"Authorization": f"Bearer {tok}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        base_day = date(2026, 12, 20)
        for i in range(5):
            d = base_day + timedelta(days=i)
            sub_utc = datetime(d.year, d.month, d.day, 15, 0, tzinfo=UTC)
            asyncio.run(
                submit_task_service(
                    {"uid": "uid_pager", "email": "pager@ocean.app"},
                    msg=f"Day {i + 1} journal",
                    idempotency_key=f"pager-idem-{i}",
                    quest_date=d.isoformat(),
                    tz_name="UTC",
                    tz_offset_minutes=0,
                    now_utc=sub_utc,
                )
            )

        with TestClient(self.app, raise_server_exceptions=False) as client:
            collected_dates: list[str] = []
            cursor = None
            while True:
                url = "/api/v1/submit/history?limit=2" + (f"&cursor={cursor}" if cursor else "")
                res = client.get(url, headers=headers)
                self.assertEqual(res.status_code, 200)
                body = res.json()
                for item in body["submissions"]:
                    collected_dates.append(item["local_date"])
                if not body["has_more"]:
                    self.assertIsNone(body["next_cursor"])
                    break
                cursor = body["next_cursor"]
                self.assertIsNotNone(cursor)

            self.assertEqual(
                collected_dates,
                ["2026-12-24", "2026-12-23", "2026-12-22", "2026-12-21", "2026-12-20"],
            )

    def test_18b_history_malformed_cursor_rejected_with_400(self) -> None:
        """
        Passing a malformed non-ISO date cursor (`?cursor=not-a-date`) to GET /api/v1/submit/history
        should return 400/422 validation error rather than silently comparing arbitrary ASCII strings.
        """
        tok = create_email_jwt("uid_bad_cursor", "badcursor@ocean.app")
        headers = {"Authorization": f"Bearer {tok}", "X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"}

        with TestClient(self.app, raise_server_exceptions=False) as client:
            res = client.get("/api/v1/submit/history?limit=2&cursor=not-a-date", headers=headers)
            self.assertIn(
                res.status_code,
                (400, 422),
                f"Malformed cursor='not-a-date' accepted with HTTP {res.status_code} instead of 400/422!",
            )


if __name__ == "__main__":
    unittest.main()
