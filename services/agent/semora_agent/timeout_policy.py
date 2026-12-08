"""Immutable-by-convention timeouts bound to one task's execution context."""
from contextlib import contextmanager
from contextvars import ContextVar

from semora_contracts import RuntimeTimeouts

_policy = ContextVar("semora_timeout_policy", default=None)


def task_timeouts() -> RuntimeTimeouts | None:
    return _policy.get()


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
