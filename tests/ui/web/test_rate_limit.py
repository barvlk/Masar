"""Tests for ui/web/rate_limit.py: at most N requests per window, per key."""

from tracker.ui.web import rate_limit
from tracker.ui.web.rate_limit import RateLimiter


class FakeClock:
    """A clock the test moves by hand, so no test has to really wait."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_allows_up_to_the_limit_then_refuses() -> None:
    limiter = RateLimiter(3, 60, FakeClock())
    assert [limiter.allow("ip") for _ in range(4)] == [True, True, True, False]


def test_keys_are_counted_separately() -> None:
    """One noisy address doesn't block everyone else."""
    limiter = RateLimiter(1, 60, FakeClock())
    assert limiter.allow("a")
    assert limiter.allow("b")
    assert not limiter.allow("a")


def test_old_requests_leave_the_window() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 60, clock)
    limiter.allow("ip")
    limiter.allow("ip")
    clock.now += 60  # exactly one window later
    assert limiter.allow("ip")


def test_window_slides_instead_of_resetting_all_at_once() -> None:
    """A request from 30 s ago still counts; one from 61 s ago doesn't."""
    clock = FakeClock()
    limiter = RateLimiter(2, 60, clock)
    limiter.allow("ip")  # t = 0
    clock.now += 31
    limiter.allow("ip")  # t = 31
    clock.now += 30  # t = 61: the first one has left, the second hasn't
    assert limiter.allow("ip")
    assert not limiter.allow("ip")


def test_refused_requests_are_not_counted() -> None:
    """Hammering while blocked doesn't make the wait longer."""
    clock = FakeClock()
    limiter = RateLimiter(1, 60, clock)
    limiter.allow("ip")
    for _ in range(50):
        limiter.allow("ip")
    clock.now += 60
    assert limiter.allow("ip")


def test_many_addresses_do_not_grow_memory_forever(monkeypatch) -> None:  # noqa: ANN001
    """Past the sweep size, keys with nothing left in the window are removed."""
    monkeypatch.setattr(rate_limit, "_SWEEP_ABOVE", 5)
    clock = FakeClock()
    limiter = RateLimiter(1, 60, clock)
    for number in range(6):
        limiter.allow(f"ip{number}")
    clock.now += 61
    limiter.allow("new")
    assert list(limiter._hits) == ["new"]


def test_retry_after_is_the_wait_for_the_oldest_request() -> None:
    clock = FakeClock()
    limiter = RateLimiter(2, 60, clock)
    assert limiter.retry_after("ip") == 0  # never seen
    limiter.allow("ip")
    assert limiter.retry_after("ip") == 0  # one place left
    clock.now += 10.5
    limiter.allow("ip")
    assert limiter.retry_after("ip") == 50  # 49.5 rounded UP: waiting it must be enough
    clock.now += limiter.retry_after("ip")
    assert limiter.allow("ip")
