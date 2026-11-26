"""
Kết nối Redis dùng chung cho readiness check, rate limiter và cost guard.
"""
from __future__ import annotations

import logging
from typing import Optional

import redis
from redis.exceptions import RedisError

from app.config import settings

logger = logging.getLogger("agent")

_client: Optional[redis.Redis] = None
_client_url: str = ""


def get_redis() -> Optional[redis.Redis]:
    """Khởi tạo lazy Redis client từ settings.redis_url (không ping lúc import)."""
    global _client, _client_url
    url = settings.redis_url.strip()
    if not url:
        return None
    if _client is None or _client_url != url:
        _client = redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        _client_url = url
    return _client


def redis_healthy() -> bool:
    """Kiểm tra kết nối Redis phục vụ endpoint GET /ready."""
    client = get_redis()
    if client is None:
        return False
    try:
        return bool(client.ping())
    except RedisError:
        return False


def close_redis() -> None:
    """Đóng connection pool khi ứng dụng shutdown."""
    global _client, _client_url
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
        _client = None
        _client_url = ""
