"""Failure boundaries for resumable relationship work."""

import logging
import socket

import psycopg


class RelationshipCheckpointError(RuntimeError):
    """The workflow cannot safely continue without its checkpoint store."""


def fatal_error(exc):
    return isinstance(exc, (RelationshipCheckpointError, psycopg.Error)) or (
        isinstance(exc, OSError)
        and not isinstance(exc, (TimeoutError, ConnectionError, socket.gaierror, socket.herror))
    ) or (isinstance(exc, ValueError) and str(exc).startswith('Unknown source dialect'))


def log_failure(stage, unit, exc):
    logging.getLogger('semora.model').warning(
        'Relationship work failed stage=%s unit=%s type=%s',
        stage, unit, type(exc).__name__, exc_info=(type(exc), exc, exc.__traceback__),
    )
