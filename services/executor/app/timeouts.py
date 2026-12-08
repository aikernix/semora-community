"""Separate metadata scan budgets from interactive business query limits."""
import os
from contextlib import contextmanager
from contextvars import ContextVar


_scan_timeout = ContextVar("scan_timeout_ms", default=None)


@contextmanager
def scan_budget(timeout_ms):
    token = _scan_timeout.set(timeout_ms)
    try:
        yield
    finally:
        _scan_timeout.reset(token)


def scan_timeout_ms():
    return _scan_timeout.get() or max(100, int(os.getenv('SCAN_TIMEOUT_MS', '60000')))


def query_timeout_ms():
    return max(100, int(os.getenv('QUERY_TIMEOUT_MS', '30000')))


def relationship_profile_timeout_ms():
    return min(30000, max(100, int(os.getenv('RELATIONSHIP_PROFILE_TIMEOUT_MS', '30000'))))
