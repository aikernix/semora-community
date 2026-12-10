"""Retry independent knowledge work once and report only its local failure."""
import asyncio
from contextvars import ContextVar
import logging

from .model import TaskSupersededError

logger = logging.getLogger(__name__)
single_model_attempt = ContextVar("semora_knowledge_single_model_attempt", default=False)


async def retry_knowledge_step(stage, operation, *, timeout=None, model_call=False):
    """Return None after two failed attempts. Cancellation still ends the stale task."""
    for attempt in (1, 2):
        try:
            async with asyncio.timeout(timeout):
                token = single_model_attempt.set(model_call or single_model_attempt.get())
                try:
                    return await operation()
                finally:
                    single_model_attempt.reset(token)
        except TaskSupersededError:
            raise
        except Exception:
            if attempt == 2:
                logger.warning("Knowledge step %s skipped after %s attempts", stage, attempt, exc_info=True)
            else:
                logger.info("Retrying knowledge step %s after first failure", stage)
    return None
