"""One retry budget for each independent read or structured model operation."""
import asyncio
from asyncio import sleep as retry_sleep
import logging

import httpx

from .model import (ContextLimitError, ModelRateLimitError, ModelServiceError, NoDeliveryError,
                    PermanentModelError, TaskSupersededError, retry_delay)
from .timeout_policy import reserve_extra_request, single_model_attempt, task_timeouts

logger = logging.getLogger(__name__)


async def retry_knowledge_step(stage, operation, *, timeout=None, model_call=False, split_on_limit=False):
    policy = task_timeouts()
    retries = policy.model_retries if policy else 1
    delivery = policy.delivery_retries if policy else 0
    if policy:
        timeout = policy.model_request_seconds
    for attempt in range(1 + max(retries, delivery)):
        if attempt and model_call:
            reserve_extra_request()
        try:
            async with asyncio.timeout(timeout):
                with single_model_attempt(model_call):
                    return await operation()
        except TaskSupersededError:
            raise
        except Exception as exc:
            if split_on_limit and isinstance(exc, ContextLimitError):
                raise
            limit = delivery if isinstance(exc, NoDeliveryError) else retries
            cause = exc if isinstance(exc, httpx.HTTPStatusError) else exc.__cause__
            header = exc.retry_after if isinstance(exc, ModelRateLimitError) else None
            if isinstance(cause, httpx.HTTPStatusError):
                status = cause.response.status_code
                if 400 <= status < 500 and status not in (408, 429):
                    limit = 0
                header = cause.response.headers.get("Retry-After")
            delay = retry_delay(header, attempt) if header or isinstance(
                exc, (ModelServiceError, NoDeliveryError, httpx.TransportError, TimeoutError)
            ) else 0
            if (attempt >= limit or isinstance(exc, PermanentModelError)
                    or delay > (timeout or 300)):
                logger.warning("Step %s unavailable after %s attempts", stage, attempt + 1, exc_info=True)
                break
            logger.info("Retrying step %s after %s", stage, type(exc).__name__)
            if delay:
                await retry_sleep(delay)
    return None
