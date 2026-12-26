import hashlib
import time
from typing import Dict, Tuple

from fastapi import HTTPException

from config.log.logger import logger
from config.redis.redis_client import redis_client

# In-memory fallback window counters: key -> (count, expires_at_monotonic)
_memory_windows: Dict[str, Tuple[int, float]] = {}


def _check_in_memory(key: str, time_window: int, max_requests: int) -> None:
    now = time.monotonic()
    # Periodic lightweight cleanup to keep dict bounded
    if len(_memory_windows) > 5000:
        expired = [k for k, (_, exp) in _memory_windows.items() if exp <= now]
        for k in expired:
            _memory_windows.pop(k, None)

    entry = _memory_windows.get(key)
    if entry is None or entry[1] <= now:
        current = 1
        expires_at = now + time_window
    else:
        current = entry[0] + 1
        expires_at = entry[1]

    _memory_windows[key] = (current, expires_at)
    if current > max_requests:
        ttl = max(1, int(expires_at - now))
        logger.warning(f"In-memory rate limit exceeded for key={key}. TTL={ttl}s")
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Try again in {ttl} seconds.",
        )


async def rate_limiter(
    *,
    uid: str = "",
    func_name: str,
    time_window: int,
    max_requests: int = 60,
) -> None:
    """
    Enforces a per-user, per-function rate limit.
    Uses Redis if configured; otherwise transparently falls back to in-memory counters.
    """
    key_hash = hashlib.sha1(func_name.encode()).hexdigest()
    key = f"rate_limiter:{uid}:{key_hash}"

    if redis_client is None:
        _check_in_memory(key, time_window, max_requests)
        return

    try:
        current = await redis_client.incr(key)
        if current == 1:
            await redis_client.expire(key, time_window)
        elif await redis_client.ttl(key) == -1:
            await redis_client.expire(key, time_window)

        if current > max_requests:
            ttl = await redis_client.ttl(key)
            logger.warning(f"Rate limit exceeded for user: {uid}, function: {func_name}. TTL: {ttl}s")
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded. Try again in {ttl} seconds.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"Redis unavailable in rate_limiter ({exc}); falling back to in-memory limiter.")
        _check_in_memory(key, time_window, max_requests)
