from __future__ import annotations

import unittest

from src.slack.rate_limiter import RateLimiter


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TokenBucketTests(unittest.TestCase):
    def test_burst_then_blocks_until_refill(self):
        clock = FakeClock()
        limiter = RateLimiter(per_min=60, admin_per_min=600, burst=3, max_concurrent=1, clock=clock)
        self.assertTrue(limiter.allow("U1"))
        self.assertTrue(limiter.allow("U1"))
        self.assertTrue(limiter.allow("U1"))
        self.assertFalse(limiter.allow("U1"))  # burst 소진
        clock.advance(1.0)  # 60/min = 1 token/sec
        self.assertTrue(limiter.allow("U1"))
        self.assertFalse(limiter.allow("U1"))

    def test_users_are_independent(self):
        clock = FakeClock()
        limiter = RateLimiter(per_min=60, admin_per_min=600, burst=1, max_concurrent=1, clock=clock)
        self.assertTrue(limiter.allow("U1"))
        self.assertFalse(limiter.allow("U1"))
        self.assertTrue(limiter.allow("U2"))

    def test_admin_gets_wider_quota(self):
        clock = FakeClock()
        limiter = RateLimiter(per_min=6, admin_per_min=600, burst=1, max_concurrent=1, clock=clock)
        self.assertTrue(limiter.allow("ADMIN", admin=True))
        clock.advance(1.0)
        # admin: 600/min = 10 token/sec 이므로 1초 뒤에도 이미 재충전되어 있어야 한다.
        self.assertTrue(limiter.allow("ADMIN", admin=True))


class ConcurrencyLimitTests(unittest.TestCase):
    def test_blocks_second_concurrent_request_from_same_user(self):
        limiter = RateLimiter(max_concurrent=1)
        self.assertTrue(limiter.try_acquire_concurrency("U1"))
        self.assertFalse(limiter.try_acquire_concurrency("U1"))
        limiter.release_concurrency("U1")
        self.assertTrue(limiter.try_acquire_concurrency("U1"))

    def test_users_have_independent_concurrency_slots(self):
        limiter = RateLimiter(max_concurrent=1)
        self.assertTrue(limiter.try_acquire_concurrency("U1"))
        self.assertTrue(limiter.try_acquire_concurrency("U2"))


if __name__ == "__main__":
    unittest.main()
