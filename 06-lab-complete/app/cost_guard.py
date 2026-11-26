"""
Cost guard (tiêu chí 8) — theo dõi và giới hạn chi phí LLM trên Redis.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timezone

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.config import settings
from app.redis_client import get_redis

logger = logging.getLogger("agent")

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

_local_lock = threading.Lock()
_local_daily: dict[str, float] = {}
_local_monthly: dict[str, float] = {}


def _scope_id(scope: str) -> str:
    return hashlib.sha256(scope.encode("utf-8")).hexdigest()[:16]


def _period_keys(scope: str) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    sid = _scope_id(scope)
    return (
        f"cost:daily:{sid}:{now.strftime('%Y-%m-%d')}",
        f"cost:monthly:{sid}:{now.strftime('%Y-%m')}",
    )


def check_budget(scope: str = "global") -> None:
    """Kiểm tra ngân sách ngày/tháng trước khi gọi LLM; vượt mức trả HTTP 402."""
    daily_key, monthly_key = _period_keys(scope)
    client = get_redis()

    if client is not None:
        try:
            daily_raw, monthly_raw = client.mget(daily_key, monthly_key)
            daily_spent = float(daily_raw or 0.0)
            monthly_spent = float(monthly_raw or 0.0)
        except RedisError as exc:
            logger.warning(f"redis_cost_check_fallback: {exc}")
            with _local_lock:
                daily_spent = _local_daily.get(daily_key, 0.0)
                monthly_spent = _local_monthly.get(monthly_key, 0.0)
    else:
        with _local_lock:
            daily_spent = _local_daily.get(daily_key, 0.0)
            monthly_spent = _local_monthly.get(monthly_key, 0.0)

    if daily_spent >= settings.daily_budget_usd:
        raise HTTPException(
            status_code=402,
            detail="Daily budget exceeded",
        )
    if monthly_spent >= settings.monthly_budget_usd:
        raise HTTPException(
            status_code=402,
            detail="Monthly budget exceeded",
        )


def record_cost(input_tokens: int, output_tokens: int, scope: str = "global") -> float:
    """Tính chi phí request và cộng dồn vào Redis, trả về chi phí request (USD)."""
    cost = (input_tokens / 1000.0) * PRICE_INPUT_PER_1K + (
        output_tokens / 1000.0
    ) * PRICE_OUTPUT_PER_1K
    daily_key, monthly_key = _period_keys(scope)
    client = get_redis()

    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.incrbyfloat(daily_key, cost)
            pipe.expire(daily_key, 2 * 24 * 3600)
            pipe.incrbyfloat(monthly_key, cost)
            pipe.expire(monthly_key, 32 * 24 * 3600)
            pipe.execute()
            return cost
        except RedisError as exc:
            logger.warning(f"redis_cost_record_fallback: {exc}")

    with _local_lock:
        _local_daily[daily_key] = _local_daily.get(daily_key, 0.0) + cost
        _local_monthly[monthly_key] = _local_monthly.get(monthly_key, 0.0) + cost
    return cost
