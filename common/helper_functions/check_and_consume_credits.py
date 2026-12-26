"""
Checks whether a user has valid access to the system based on their premium status.
Gracefully skips Redis caching when Redis is not configured.
"""

import asyncio
from datetime import datetime

from config.db.mongo_users_collection import users_collection
from config.log.logger import logger
from config.redis.redis_client import redis_client


async def _update_redis_cache(uid: str, cache_key: str, premium_expiry_date: datetime) -> None:
    if redis_client is None:
        return
    try:
        await redis_client.set(
            name=cache_key,
            value=premium_expiry_date.isoformat(),
            ex=86400,
        )
    except Exception as exc:
        logger.warning(f"[{uid}] Failed to update Redis cache: {exc}")


async def check_and_consume_credits_or_premium(*, uid: str, minimum_required_credits: int) -> bool:
    cache_key = f"check_and_consume_credits_or_premium:{uid}:premium_expiry"

    if redis_client is not None:
        try:
            cached_data = await redis_client.get(cache_key)
            if cached_data:
                if isinstance(cached_data, bytes):
                    cached_data = cached_data.decode("utf-8")
                premium_expiry_date = datetime.fromisoformat(cached_data)
                if premium_expiry_date >= datetime.now():
                    return True
        except Exception as exc:
            logger.warning(f"[{uid}] Redis unavailable, falling back to MongoDB: {exc}")

    try:
        user = await users_collection.find_one({"uid": uid})
        if not user:
            return False

        premium_expiry_date = user.get("premium_expiry_date")
        if premium_expiry_date and premium_expiry_date >= datetime.now():
            asyncio.create_task(_update_redis_cache(uid, cache_key, premium_expiry_date))
            return True
        return False
    except Exception as exc:
        logger.exception(f"[{uid}] Error during MongoDB access check: {exc}")
        return False
