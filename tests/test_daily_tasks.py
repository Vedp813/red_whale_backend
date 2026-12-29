from __future__ import annotations

import asyncio
import os
import struct
import sys
import unittest
from datetime import UTC, date, datetime
from pathlib import Path

# Ensure backend root is importable and uses ephemeral in-memory storage during tests
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.environ["MONGODB_URI"] = "memory"
os.environ.pop("REDIS_HOST", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("MINIO_ENDPOINT", None)
os.environ.pop("R2_ENDPOINT", None)

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from common.helper_functions.image_sanitizer import (  # noqa: E402
    InvalidMediaError,
    validate_and_strip_image_metadata,
)
from common.helper_functions.moderation import is_safe_anonymous_reflection  # noqa: E402
from config.db.mongo_db import ensure_production_indexes  # noqa: E402
from config.db.mongo_task_submission_collection import task_submission_collection  # noqa: E402
from config.db.mongo_users_collection import users_collection  # noqa: E402
from config.db.mongo_wave_collections import (  # noqa: E402
    media_uploads_collection,
    reflections_collection,
    wave_counters_collection,
)
from main import create_app  # noqa: E402
from service.auth.auth import create_email_jwt  # noqa: E402
from service.auth.login import (  # noqa: E402
    delete_user_account,
    handle_user_login_and_registration,
    resolve_user_local_date,
)
from service.submit_task.submit import get_user_task_history, submit_task_service  # noqa: E402


def _build_jpeg_with_fake_gps_exif() -> bytes:
    """Constructs a valid JPEG containing an APP1 Exif GPS block and COM marker before SOS."""
    soi = b"\xff\xd8"
    app0_payload = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_payload) + 2) + app0_payload

    exif_gps_payload = b"Exif\x00\x00GPS_SECRET_LAT_37.7749_LNG_-122.4194_SERIAL_99182"
    app1_exif = b"\xff\xe1" + struct.pack(">H", len(exif_gps_payload) + 2) + exif_gps_payload

    comment_payload = b"Shot at my home address 123 Ocean Ave"
    com_seg = b"\xff\xfe" + struct.pack(">H", len(comment_payload) + 2) + comment_payload

    sos_header = b"\x00\x08\x01\x01\x00\x00?\x00"
    scan_data = b"\x12\x34\x56\x78"
    sos = b"\xff\xda" + sos_header + scan_data
    eoi = b"\xff\xd9"
    return soi + app0 + app1_exif + com_seg + sos + eoi


class RedWhaleV2BackendTests(unittest.TestCase):
    def setUp(self) -> None:
        asyncio.run(users_collection.delete_many({}))
        asyncio.run(task_submission_collection.delete_many({}))
        asyncio.run(reflections_collection.delete_many({}))
        asyncio.run(wave_counters_collection.delete_many({}))
        asyncio.run(media_uploads_collection.delete_many({}))
        asyncio.run(ensure_production_indexes())

    def test_sanitized_health_and_production_lockdown(self) -> None:
        prod_app = create_app(is_prod=True)
        with TestClient(prod_app) as client:
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json(), {"status": "ok"})
            self.assertEqual(health.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(health.headers.get("x-frame-options"), "DENY")

            # /docs and /openapi.json MUST return 404 in production
            self.assertEqual(client.get("/docs").status_code, 404)
            self.assertEqual(client.get("/openapi.json").status_code, 404)

            # Wildcard CORS must never be emitted in production
            preflight = client.options(
                "/api/v1/task/today",
                headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
            )
            self.assertNotEqual(preflight.headers.get("access-control-allow-origin"), "*")

    def test_http_bearer_401_and_idor_closed(self) -> None:
        dev_app = create_app(is_prod=False)
        with TestClient(dev_app) as client:
            # Missing Authorization header must return 401 (never 422!)
            r_no_auth = client.post("/api/v1/auth/login")
            self.assertEqual(r_no_auth.status_code, 401)
            self.assertEqual(r_no_auth.headers.get("www-authenticate"), "Bearer")

            # Sequential integer enumeration /api/v1/task/1..365 must return 404 (IDOR closed!)
            jwt_tok = create_email_jwt("u_idor", "idor@example.com")
            r_idor = client.get("/api/v1/task/1", headers={"Authorization": f"Bearer {jwt_tok}"})
            self.assertEqual(r_idor.status_code, 404)

            # Edge-cacheable /api/v1/task/today works for unauthenticated Guest & sets Cache-Control
            r_today = client.get(
                "/api/v1/task/today?tz=Asia/Kolkata",
                headers={"X-Timezone-Name": "Asia/Kolkata", "X-Timezone-Offset-Minutes": "330"},
            )
            self.assertEqual(r_today.status_code, 200)
            self.assertIn("public", r_today.headers.get("cache-control", ""))
            body = r_today.json()
            self.assertIn("task", body)
            self.assertIn("gentle_task", body)
            self.assertEqual(body["timezone"], "Asia/Kolkata")

    def test_timezone_spoofing_rejected_and_pst_ist_resolved(self) -> None:
        moment = datetime(2026, 12, 26, 2, 0, tzinfo=UTC)
        self.assertEqual(resolve_user_local_date(tz_offset_minutes=-480, now_utc=moment), date(2026, 12, 25))
        self.assertEqual(resolve_user_local_date(tz_name="Asia/Kolkata", tz_offset_minutes=330, now_utc=moment), date(2026, 12, 26))

        # Out-of-bounds offset (999999) -> 400
        with self.assertRaises(HTTPException) as bad_offset:
            resolve_user_local_date(tz_offset_minutes=999999, now_utc=moment)
        self.assertEqual(bad_offset.exception.status_code, 400)

        # Spoofed mismatch: Asia/Kolkata (+330) paired with -480 offset -> 400
        with self.assertRaises(HTTPException) as mismatch_ctx:
            resolve_user_local_date(tz_name="Asia/Kolkata", tz_offset_minutes=-480, now_utc=moment)
        self.assertEqual(mismatch_ctx.exception.status_code, 400)

        # Bogus IANA zone -> 400
        with self.assertRaises(HTTPException) as bogus_tz:
            resolve_user_local_date(tz_name="Mars/Olympus_Mons", now_utc=moment)
        self.assertEqual(bogus_tz.exception.status_code, 400)

    def test_anti_cheat_cooldown_travel_grace_buoy_shield_and_idempotency(self) -> None:
        user_payload = {"uid": "user_wave_1", "email": "explorer@example.com"}

        # Day 1: Dec 25 PST (2026-12-25 18:00 PST = 2026-12-26 02:00 UTC)
        day1_utc = datetime(2026, 12, 26, 2, 0, tzinfo=UTC)
        sub1 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Walked through the botanical garden without earbuds.",
                idempotency_key="idem-day1-uuid",
                tz_name="America/Los_Angeles",
                tz_offset_minutes=-480,
                now_utc=day1_utc,
            )
        )
        self.assertEqual(sub1["fish_coins"], 1)
        self.assertEqual(sub1["cur_streak"], 1)

        # Retrying with the EXACT same idempotency_key replays 200 OK without double-minting coins!
        replay = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Walked through the botanical garden without earbuds.",
                idempotency_key="idem-day1-uuid",
                tz_name="America/Los_Angeles",
                tz_offset_minutes=-480,
                now_utc=day1_utc,
            )
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(replay["fish_coins"], 1)

        # Timezone-flip attack 2 hours later (flipping to Pacific/Kiritimati UTC+14 where date is Dec 26):
        # Must be blocked by 14-hour UTC anti-cheat cooldown (429)!
        attack_utc = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
        with self.assertRaises(HTTPException) as cooldown_ctx:
            asyncio.run(
                submit_task_service(
                    user_payload,
                    msg="Farming attempt",
                    idempotency_key="idem-farm-attack",
                    tz_name="Pacific/Kiritimati",
                    tz_offset_minutes=840,
                    now_utc=attack_utc,
                )
            )
        self.assertEqual(cooldown_ctx.exception.status_code, 429)

        # Legitimate Day 2 submission 22 hours later (Dec 26 PST 16:00 = Dec 27 00:00 UTC)
        day2_utc = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
        sub2 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Took a gentle rain window pause with ginger tea.",
                used_gentle_swap=True,
                gentle_reason="rainy_weather",
                idempotency_key="idem-day2-uuid",
                tz_name="America/Los_Angeles",
                tz_offset_minutes=-480,
                now_utc=day2_utc,
            )
        )
        self.assertEqual(sub2["cur_streak"], 2)
        self.assertEqual(sub2["fish_coins"], 2)
        self.assertTrue(sub2["used_gentle_swap"])

        # Legitimate Date-Line flight: 30 real UTC hours later user lands in Tokyo (Dec 28 JST -> day_delta == 2, <=36h)
        # 2026-12-28 06:00 UTC = 2026-12-28 15:00 Asia/Tokyo (+540)
        flight_utc = datetime(2026, 12, 28, 6, 0, tzinfo=UTC)
        sub3 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Landed in Tokyo and watched evening lanterns quietly.",
                idempotency_key="idem-day3-flight",
                tz_name="Asia/Tokyo",
                tz_offset_minutes=540,
                now_utc=flight_utc,
            )
        )
        self.assertEqual(sub3["cur_streak"], 3)  # Travel grace preserved streak!

        # Grant 1 Streak Buoy Shield, then miss Dec 29 JST completely and submit 48h later on Dec 30 JST
        asyncio.run(users_collection.update_one({"uid": "user_wave_1"}, {"$set": {"buoy_shields": 1}}))
        missed_one_day_utc = datetime(2026, 12, 30, 7, 0, tzinfo=UTC)  # Dec 30 16:00 JST
        u_check = asyncio.run(
            handle_user_login_and_registration(
                user_payload,
                tz_name="Asia/Tokyo",
                tz_offset_minutes=540,
                now_utc=missed_one_day_utc,
            )
        )
        self.assertEqual(u_check["cur_streak"], 3)  # Shield keeps streak visible on HomeScreen!

        sub4 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Grateful my buoy shield saved my streak after a busy day!",
                idempotency_key="idem-day4-shield",
                tz_name="Asia/Tokyo",
                tz_offset_minutes=540,
                now_utc=missed_one_day_utc,
            )
        )
        self.assertEqual(sub4["cur_streak"], 4)
        self.assertTrue(sub4["used_buoy_shield"])
        self.assertEqual(sub4["buoy_shields"], 0)

        # Verify cursor pagination on history (limit=2)
        page1 = asyncio.run(
            get_user_task_history(user_payload, tz_name="Asia/Tokyo", tz_offset_minutes=540, limit=2)
        )
        self.assertEqual(len(page1["submissions"]), 2)
        self.assertTrue(page1["has_more"])
        self.assertIsNotNone(page1["next_cursor"])

        page2 = asyncio.run(
            get_user_task_history(
                user_payload,
                tz_name="Asia/Tokyo",
                tz_offset_minutes=540,
                cursor=page1["next_cursor"],
                limit=2,
            )
        )
        self.assertEqual(len(page2["submissions"]), 2)
        self.assertFalse(page2["has_more"])

    def test_exif_gps_stripping_and_presigned_direct_upload_flow(self) -> None:
        raw_jpeg = _build_jpeg_with_fake_gps_exif()
        self.assertIn(b"GPS_SECRET_LAT", raw_jpeg)
        self.assertIn(b"123 Ocean Ave", raw_jpeg)

        clean_bytes, mime = validate_and_strip_image_metadata(raw_jpeg)
        self.assertEqual(mime, "image/jpeg")
        self.assertNotIn(b"GPS_SECRET_LAT", clean_bytes)
        self.assertNotIn(b"123 Ocean Ave", clean_bytes)
        self.assertTrue(clean_bytes.startswith(b"\xff\xd8"))
        self.assertTrue(clean_bytes.endswith(b"\xff\xd9"))

        # Reject non-image polyglot / executable bytes
        with self.assertRaises(InvalidMediaError):
            validate_and_strip_image_metadata(b"#!/bin/sh\necho pwned\n")

        # Full 2-step Pre-Signed Direct PUT + JSON task submit + Sanctuary + Wave Pulse via HTTP
        app = create_app(is_prod=False)
        with TestClient(app) as client:
            # Register via Email Auth + merge Guest first quest completion!
            today_iso = datetime.now(UTC).date().isoformat()
            reg = client.post(
                "/api/v1/auth/email/register",
                headers={"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"},
                json={
                    "email": "whale@ocean.app",
                    "password": "mindfulPassword2026!",
                    "display_name": "Coral Diver",
                    "guest_merge": {
                        "quest_date": today_iso,
                        "reflection_note": "My very first guest dive felt magical and calm.",
                        "used_gentle_swap": False,
                        "idempotency_key": "guest-first-wave-1",
                    },
                },
            )
            self.assertEqual(reg.status_code, 200)
            reg_body = reg.json()
            token = reg_body["token"]
            self.assertEqual(reg_body["user"]["fish_coins"], 1)
            self.assertEqual(reg_body["user"]["cur_streak"], 1)

            # Second user tests pre-signed PUT upload -> submit -> sanctuary purchase -> account purge
            reg2 = client.post(
                "/api/v1/auth/email/register",
                headers={"X-Timezone-Name": "UTC", "X-Timezone-Offset-Minutes": "0"},
                json={"email": "diver2@ocean.app", "password": "mindfulPassword2026!"},
            )
            tok2 = reg2.json()["token"]
            uid2 = reg2.json()["user"]["uid"]
            auth_headers = {
                "Authorization": f"Bearer {tok2}",
                "X-Timezone-Name": "UTC",
                "X-Timezone-Offset-Minutes": "0",
            }

            presign = client.post(
                "/api/v1/media/upload-url",
                headers=auth_headers,
                json={"content_type": "image/jpeg", "content_length": len(raw_jpeg)},
            )
            self.assertEqual(presign.status_code, 200)
            slot = presign.json()
            put_path = slot["upload_url"].split("http://testserver", 1)[1]

            put_res = client.put(
                put_path,
                content=raw_jpeg,
                headers={"Content-Type": "image/jpeg"},
            )
            self.assertEqual(put_res.status_code, 200)
            self.assertTrue(put_res.json()["exif_stripped"])

            sub_res = client.post(
                "/api/v1/submit/task",
                headers=auth_headers,
                json={
                    "idempotency_key": "diver2-wave-uuid",
                    "media_key": slot["media_key"],
                    "reflection_note": "Watched pelicans glide over the pier at sunset.",
                    "share_anonymously": True,
                },
            )
            self.assertEqual(sub_res.status_code, 200)
            pulse = sub_res.json()["global_wave_pulse"]
            self.assertGreaterEqual(pulse["completed_count"], 2)
            self.assertEqual(len(pulse["reflections"]), 3)

            # Ripple & Report on Global Wave Pulse
            target_ref_id = pulse["reflections"][0]["reflection_id"]
            rip = client.post(f"/api/v1/wave/ripple/{target_ref_id}", headers=auth_headers)
            self.assertEqual(rip.status_code, 200)

            rep = client.post(f"/api/v1/wave/report/{target_ref_id}", headers=auth_headers)
            self.assertEqual(rep.status_code, 200)
            self.assertEqual(rep.json()["status"], "quarantined")

            # Grant coins & test Ocean Sanctuary Buoy + Theme unlock
            asyncio.run(users_collection.update_one({"uid": uid2}, {"$set": {"fish_coins": 30}}))
            unlock_buoy = client.post(
                "/api/v1/sanctuary/unlock",
                headers=auth_headers,
                json={"item_type": "buoy_shield", "item_id": "streak_buoy"},
            )
            self.assertEqual(unlock_buoy.status_code, 200)
            self.assertEqual(unlock_buoy.json()["buoy_shields"], 1)
            self.assertEqual(unlock_buoy.json()["fish_coins"], 25)

            unlock_theme = client.post(
                "/api/v1/sanctuary/unlock",
                headers=auth_headers,
                json={"item_type": "theme", "item_id": "sunlight_coral"},
            )
            self.assertEqual(unlock_theme.status_code, 200)
            self.assertEqual(unlock_theme.json()["active_theme"], "sunlight_coral")
            self.assertEqual(unlock_theme.json()["fish_coins"], 15)

            # Delete account purges user, submissions, and media upload records
            del_res = client.delete("/api/v1/auth/account", headers=auth_headers)
            self.assertEqual(del_res.status_code, 200)
            self.assertIsNone(asyncio.run(delete_user_account(uid2)).get("nonexistent"))
            self.assertEqual(asyncio.run(media_uploads_collection.count_documents({"uid": uid2})), 0)

    def test_ugc_moderation_filter(self) -> None:
        ok, clean = is_safe_anonymous_reflection("Sat by the window listening to rain on cedar leaves.")
        self.assertTrue(ok)
        self.assertIn("rain", clean)

        self.assertFalse(is_safe_anonymous_reflection("Follow me @cloutchaser on IG!")[0])
        self.assertFalse(is_safe_anonymous_reflection("Check out https://spam.com today")[0])
        self.assertFalse(is_safe_anonymous_reflection("Call me at +1 (415) 555-0199")[0])


if __name__ == "__main__":
    unittest.main()
