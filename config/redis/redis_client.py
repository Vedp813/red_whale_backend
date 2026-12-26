import os
from dotenv import load_dotenv

load_dotenv()

redis_url = (os.getenv("REDIS_URL") or "").strip()
redis_host = (os.getenv("REDIS_HOST") or "").strip()
redis_port_raw = (os.getenv("REDIS_PORT") or "6379").strip()
redis_password = os.getenv("REDIS_PASSWORD") or None

if redis_url:
    import redis.asyncio as aioredis

    redis_client = aioredis.from_url(redis_url, decode_responses=True)
elif redis_host:
    import redis.asyncio as aioredis

    redis_client = aioredis.Redis(
        host=redis_host,
        port=int(redis_port_raw),
        password=redis_password,
        decode_responses=True,
    )
else:
    # Optional on Render: rate_limiter automatically falls back to in-memory counters
    redis_client = None
