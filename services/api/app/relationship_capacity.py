"""Admission shared by online analysis and the offline service."""
import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

from .settings import settings_service

logger = logging.getLogger("semora.model")


def model_concurrency():
    return settings_service.get().relationship_model_concurrency


class ModelCapacity:
    def __init__(self):
        self.changed = asyncio.Event()
        self.active = 0

    @asynccontextmanager
    async def slot(self, source="online"):
        started = time.monotonic()
        while self.active >= model_concurrency():
            await self.changed.wait()
        self.active += 1
        logger.info(json.dumps({"event": "relationship.capacity.acquired", "source": source,
                                "active": self.active, "limit": model_concurrency(),
                                "wait_ms": round(1000 * (time.monotonic() - started))}))
        try:
            yield
        finally:
            self.active -= 1
            self.settings_changed()
            logger.info(json.dumps({"event": "relationship.capacity.released", "source": source,
                                    "active": self.active, "limit": model_concurrency()}))

    def settings_changed(self):
        previous = self.changed
        self.changed = asyncio.Event()
        previous.set()


_capacities = WeakKeyDictionary()


def model_capacity():
    loop = asyncio.get_running_loop()
    if loop not in _capacities:
        _capacities[loop] = ModelCapacity()
    return _capacities[loop]
