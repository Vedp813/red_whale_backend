import asyncio
import io
import os
import sys
import unittest
from datetime import date, datetime, UTC
from pathlib import Path

# Ensure backend root is importable and uses ephemeral in-memory storage during tests
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.environ["MONGODB_URI"] = "memory"
os.environ.pop("REDIS_HOST", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("MINIO_ENDPOINT", None)

from fastapi import HTTPException, UploadFile  # noqa: E402

from api.health_probes.health import health_probe  # noqa: E402
from config.db.mongo_task_submission_collection import task_submission_collection  # noqa: E402
from config.db.mongo_users_collection import users_collection  # noqa: E402
from service.auth.login import (  # noqa: E402
    delete_user_account,
    handle_user_login_and_registration,
    resolve_user_local_date,
)
from service.fetch_task.get_task import get_task_by_id  # noqa: E402
from service.submit_task.submit import get_user_task_history, submit_task_service  # noqa: E402


class DailyLocalTimeBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        asyncio.run(users_collection.delete_many({}))
        asyncio.run(task_submission_collection.delete_many({}))

    def test_health_probe_has_no_rate_limit(self) -> None:
        for _ in range(25):
            res = asyncio.run(health_probe())
            self.assertEqual(res["status"], "healthy")

    def test_local_timezone_resolution_across_pst_and_ist(self) -> None:
        # 2026-12-26 02:00 UTC is still Dec 25 (6:00 PM) in PST (-480),
        # while already Dec 26 (7:30 AM) in IST (+330).
        moment = datetime(2026, 12, 26, 2, 0, tzinfo=UTC)
        self.assertEqual(resolve_user_local_date(tz_offset_minutes=-480, now_utc=moment), date(2026, 12, 25))
        self.assertEqual(resolve_user_local_date(tz_offset_minutes=330, now_utc=moment), date(2026, 12, 26))
        self.assertEqual(resolve_user_local_date(tz_name="Asia/Kolkata", now_utc=moment), date(2026, 12, 26))

    def test_daily_task_unlock_streak_continuity_and_missed_day_reset(self) -> None:
        user_payload = {"uid": "user_pst_1", "email": "friend@example.com"}
        pst = -480  # UTC-8

        # Day 1 (Dec 25 local PST): 2026-12-26 03:00 UTC -> 2026-12-25 19:00 PST
        day1_utc = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)
        u1 = asyncio.run(
            handle_user_login_and_registration(user_payload, tz_offset_minutes=pst, now_utc=day1_utc)
        )
        self.assertEqual(u1["cur_task_id"], 0)
        self.assertEqual(u1["cur_task_status"], "NOT_DONE")
        self.assertEqual(u1["cur_task_local_date"], "2026-12-25")

        # Submit Day 1 WITHOUT an image (text-only submission must succeed!)
        sub1 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Called my college roommate!",
                image=None,
                tz_offset_minutes=pst,
                now_utc=day1_utc,
            )
        )
        self.assertEqual(sub1["status"], "success")
        self.assertEqual(sub1["cur_streak"], 1)
        self.assertEqual(sub1["max_streak"], 1)
        self.assertEqual(sub1["fish_coins"], 1)

        # Duplicate submit on the same local day must be rejected (400)
        with self.assertRaises(HTTPException) as dup_ctx:
            asyncio.run(
                submit_task_service(
                    user_payload,
                    msg="Second try same day",
                    image=None,
                    tz_offset_minutes=pst,
                    now_utc=day1_utc,
                )
            )
        self.assertEqual(dup_ctx.exception.status_code, 400)

        # Still Dec 25 PST 2 hours later (05:00 UTC = 21:00 PST) -> still DONE, task 0
        same_day_later = datetime(2026, 12, 26, 5, 0, tzinfo=UTC)
        u1_later = asyncio.run(
            handle_user_login_and_registration(user_payload, tz_offset_minutes=pst, now_utc=same_day_later)
        )
        self.assertEqual(u1_later["cur_task_status"], "DONE")
        self.assertEqual(u1_later["cur_task_id"], 0)

        # Day 2 (Dec 26 PST): 2026-12-26 08:05 UTC = 00:05 AM Dec 26 PST (5 mins past local midnight!)
        day2_utc = datetime(2026, 12, 26, 8, 5, tzinfo=UTC)
        u2 = asyncio.run(
            handle_user_login_and_registration(user_payload, tz_offset_minutes=pst, now_utc=day2_utc)
        )
        self.assertEqual(u2["cur_task_id"], 1)
        self.assertEqual(u2["cur_task_status"], "NOT_DONE")
        self.assertEqual(u2["cur_streak"], 1)  # Preserved from yesterday!
        self.assertEqual(u2["cur_task_local_date"], "2026-12-26")

        # Submit Day 2 WITH an optional photo
        fake_img = UploadFile(filename="park.jpg", file=io.BytesIO(b"\xff\xd8\xff\xe0fakejpeg"))
        sub2 = asyncio.run(
            submit_task_service(
                user_payload,
                msg="Walked in Golden Gate Park",
                image=fake_img,
                tz_offset_minutes=pst,
                now_utc=day2_utc,
            )
        )
        self.assertEqual(sub2["cur_streak"], 2)
        self.assertEqual(sub2["max_streak"], 2)
        self.assertEqual(sub2["fish_coins"], 2)

        # Month-end rollover check: user skips Dec 27 completely and opens on Dec 28 PST!
        day4_utc = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
        u4 = asyncio.run(
            handle_user_login_and_registration(user_payload, tz_offset_minutes=pst, now_utc=day4_utc)
        )
        self.assertEqual(u4["cur_task_id"], 2)
        self.assertEqual(u4["cur_task_status"], "NOT_DONE")
        self.assertEqual(u4["cur_streak"], 0)  # Reset because Dec 27 was missed!
        self.assertEqual(u4["max_streak"], 2)  # Max streak preserved!

        # Verify history & task lookup & account deletion
        task2 = asyncio.run(get_task_by_id(2))
        self.assertEqual(task2["task_id"], 2)

        history = asyncio.run(get_user_task_history(user_payload, tz_offset_minutes=pst))
        self.assertEqual(len(history["submissions"]), 2)

        deleted = asyncio.run(delete_user_account("user_pst_1"))
        self.assertEqual(deleted["status"], "deleted")
        self.assertIsNone(asyncio.run(users_collection.find_one({"uid": "user_pst_1"})))


if __name__ == "__main__":
    unittest.main()
