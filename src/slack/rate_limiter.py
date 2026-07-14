"""사용자별 rate limiting.

token bucket으로 분당 질문 수를 제한하고, 사용자당 동시 처리 개수를 제한해
한 사용자가 worker pool 슬롯을 독점하지 못하게 한다. 관리자는 별도의 더 넓은
쿼터를 사용한다.
"""
from __future__ import annotations

import threading
import time

from config import config

_MAX_TRACKED_USERS = 5000
_STALE_AFTER_SECONDS = 3600


class RateLimiter:
    def __init__(
        self,
        *,
        per_min: float | None = None,
        admin_per_min: float | None = None,
        burst: int | None = None,
        max_concurrent: int | None = None,
        clock=time.monotonic,
    ) -> None:
        self._per_min = per_min if per_min is not None else config.rate_limit_per_user_per_min
        self._admin_per_min = admin_per_min if admin_per_min is not None else config.rate_limit_admin_per_min
        self._burst = burst if burst is not None else config.rate_limit_burst
        self._max_concurrent = max_concurrent if max_concurrent is not None else config.max_concurrent_per_user
        self._clock = clock
        self._lock = threading.Lock()
        # user_id -> (tokens, last_touch_monotonic)
        self._buckets: dict[str, tuple[float, float]] = {}
        self._concurrent: dict[str, int] = {}

    def _prune_stale(self, now: float) -> None:
        if len(self._buckets) <= _MAX_TRACKED_USERS:
            return
        stale = [uid for uid, (_, seen) in self._buckets.items() if now - seen > _STALE_AFTER_SECONDS]
        for uid in stale:
            self._buckets.pop(uid, None)

    def allow(self, user_id: str | None, *, admin: bool = False) -> bool:
        """분당 허용량을 초과하지 않았으면 토큰 1개를 소비하고 True를 반환한다."""
        key = user_id or "?"
        capacity = float(self._burst)
        refill_per_sec = (self._admin_per_min if admin else self._per_min) / 60.0
        now = self._clock()
        with self._lock:
            self._prune_stale(now)
            tokens, last_touch = self._buckets.get(key, (capacity, now))
            tokens = min(capacity, tokens + max(0.0, now - last_touch) * refill_per_sec)
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1.0, now)
            return True

    def try_acquire_concurrency(self, user_id: str | None) -> bool:
        """사용자당 동시 처리 개수 상한(MAX_CONCURRENT_PER_USER)을 확인하고 슬롯을 점유한다."""
        key = user_id or "?"
        with self._lock:
            current = self._concurrent.get(key, 0)
            if current >= self._max_concurrent:
                return False
            self._concurrent[key] = current + 1
            return True

    def release_concurrency(self, user_id: str | None) -> None:
        key = user_id or "?"
        with self._lock:
            current = self._concurrent.get(key, 0)
            if current <= 1:
                self._concurrent.pop(key, None)
            else:
                self._concurrent[key] = current - 1
