"""Immutable-by-convention timeouts bound to one task's execution context."""
from contextlib import contextmanager
from contextvars import ContextVar

from semora_contracts import RuntimeTimeouts

_policy = ContextVar("semora_timeout_policy", default=None)


def task_timeouts() -> RuntimeTimeouts | None:
    return _policy.get()


def model_stage_budget(default):
    """Outer guard for optional work, allowing all configured request attempts."""
    policy = task_timeouts()
    if not policy:
        return default
    retries = max(policy.model_retries, policy.delivery_retries)
    return policy.model_request_seconds * (1 + 2 * retries)


@contextmanager
def bind_timeouts(policy: RuntimeTimeouts | None):
    token = _policy.set(policy)
    try:
        yield
    finally:
        _policy.reset(token)


_extra_request = ContextVar("semora_extra_model_request", default=None)


@contextmanager
def count_extra_requests(reserve):
    token = _extra_request.set(reserve)
    try:
        yield
    finally:
        _extra_request.reset(token)


def reserve_extra_request():
    reserve = _extra_request.get()
    if reserve is not None:
        reserve()



_single_model_attempt = ContextVar("semora_single_model_attempt", default=False)


def model_attempt_isolated():
    return _single_model_attempt.get()


@contextmanager
def single_model_attempt(enabled=True):
    token = _single_model_attempt.set(enabled or _single_model_attempt.get())
    try:
        yield
    finally:
        _single_model_attempt.reset(token)
