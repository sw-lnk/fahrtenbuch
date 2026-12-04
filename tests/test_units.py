from __future__ import annotations

from fahrtenbuch import auth
from fahrtenbuch.timeutil import fmt_dt, fmt_km


def test_password_hash_roundtrip():
    h = auth.hash_password("korrekt-pferd")
    assert auth.verify_password("korrekt-pferd", h)
    assert not auth.verify_password("falsch", h)
    assert not auth.verify_password("x", "kaputt")


def test_throttle_blocks_after_max_failures():
    t = auth.LoginThrottle(max_failures=3, window_seconds=60)
    for _ in range(3):
        assert not t.is_blocked("k")
        t.register_failure("k")
    assert t.is_blocked("k")
    t.reset("k")
    assert not t.is_blocked("k")


def test_formatting():
    assert fmt_dt("2026-11-30T14:05") == "30.11.2026 14:05"
    assert fmt_dt(None) == "–"
    assert fmt_km(123456) == "123.456"
    assert fmt_km(None) == "–"


def test_throttle_memory_is_bounded():
    t = auth.LoginThrottle(max_failures=3, window_seconds=60, max_keys=100)
    for i in range(1000):
        t.register_failure(f"ip|user{i}")
    assert len(t) <= 100
    assert t.is_blocked("ip|user999") is False  # one failure only
    for _ in range(3):
        t.register_failure("ip|user999")
    assert t.is_blocked("ip|user999")
