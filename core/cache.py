"""
Asynchronous Redis Caching Client & High-Speed Decorator.
Supports sub-second / short TTL caching for real-time market data & quote queries.
"""
import functools
import json
import logging
from typing import Optional, Callable, Any
import redis.asyncio as aioredis
from core.config import settings

logger = logging.getLogger(__name__)

# Connection-pooled singleton Redis client
_redis_client: Optional[aioredis.Redis] = None

def get_redis_client() -> aioredis.Redis:
    """Returns a shared, connection-pooled async Redis instance."""
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            max_connections=50,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
        )
    return _redis_client


def cache_response(expire_seconds: int = 5, key_prefix: str = "cache"):
    """
    Decorator for async FastAPI route endpoints or service methods.
    Caches function responses as serialized JSON in Redis for `expire_seconds`.
    Gracefully falls back to running the endpoint directly if Redis is unreachable.
    """
    def decorator(func: Callable):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            # 1. Build a deterministic cache key from prefix and arguments
            cache_kwargs = {
                k: str(v)
                for k, v in kwargs.items()
                if not hasattr(v, "__dict__") and not k.startswith("db") and not k.startswith("current_user")
            }
            cache_key = f"{key_prefix}:{func.__name__}:{json.dumps(cache_kwargs, sort_keys=True)}"

            client = get_redis_client()
            
            # 2. Try fetching from Redis
            try:
                cached_data = await client.get(cache_key)
                if cached_data is not None:
                    return json.loads(cached_data)
            except Exception as e:
                logger.debug(f"Redis cache miss/error for key {cache_key}: {e}")

            # 3. Execute original async endpoint/function
            result = await func(*args, **kwargs)

            # 4. Save result to Redis asynchronously with short TTL
            try:
                if result is not None:
                    await client.set(
                        cache_key,
                        json.dumps(result, default=str),
                        ex=expire_seconds
                    )
            except Exception as e:
                logger.debug(f"Failed to store result in Redis for key {cache_key}: {e}")

            return result

        return wrapper
    return decorator
