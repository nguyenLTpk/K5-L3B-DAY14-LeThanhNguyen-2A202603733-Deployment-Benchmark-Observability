"""
Rate limiting (tiêu chí 7) — sliding window 60s lưu trên Redis.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.config import settings
from app.redis_client import get_redis

logger = logging.getLogger("agent")

WINDOW_SECONDS = 60

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry = math.ceil(window)
    if oldest[2] then
        retry = math.max(1, math.ceil(tonumber(oldest[2]) + window - now))
    end
    return {0, retry}
end

redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window))
return {1, 0}
"""

_local_lock = threading.Lock()
_local_windows: dict[str, deque[float]] = defaultdict(deque)


def _key_digest(raw_key: str) -> str:
    """Hash API key trước khi làm Redis key để tránh lưu key thô."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]


def _check_memory_fallback(bucket_id: str, limit: int, now: float) -> int | None:
    """Fallback cục bộ chỉ dùng khi Redis không khả dụng."""
    with _local_lock:
        window = _local_windows[bucket_id]
        cutoff = now - WINDOW_SECONDS
        while window and window[0] < cutoff:
            window.popleft()
        if len(window) >= limit:
            return max(1, int(window[0] + WINDOW_SECONDS - now) + 1)
        window.append(now)
        return None


def check_rate_limit(key: str) -> None:
    """Kiểm tra giới hạn RATE_LIMIT_PER_MINUTE trong 60 giây, vượt ngưỡng trả HTTP 429."""
    limit = settings.rate_limit_per_minute
    if limit <= 0:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(WINDOW_SECONDS)},
        )

    now = time.time()
    digest = _key_digest(key)
    redis_key = f"rate_limit:{digest}"
    client = get_redis()

    if client is not None:
        try:
            member = f"{now}:{uuid.uuid4().hex}"
            allowed, retry_after = client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                redis_key,
                now,
                WINDOW_SECONDS,
                limit,
                member,
            )
            if not int(allowed):
                raise HTTPException(
                    status_code=429,
                    detail="Rate limit exceeded. Please retry later.",
                    headers={"Retry-After": str(int(retry_after))},
                )
            return
        except HTTPException:
            raise
        except RedisError as exc:
            logger.warning(f"redis_rate_limit_fallback: {exc}")

    retry_after = _check_memory_fallback(digest, limit, now)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Please retry later.",
            headers={"Retry-After": str(retry_after)},
        )
