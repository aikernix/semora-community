"""Per-request token accounting. No runtime model lookup or tokenizer download."""
from contextvars import ContextVar
import json
import math
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

splittable = ContextVar("splittable_evidence", default=False)
WINDOW = 256 * 1024
OUTPUT_RESERVE = 16 * 1024
SAFETY = 16 * 1024
INPUT = WINDOW - OUTPUT_RESERVE - SAFETY
_CACHE_FILE = "9b5ad71b2ce5302211f9c61530b329a4922fc6a4"


@lru_cache(maxsize=1)
def tokenizer():
    cache = os.environ.get("TIKTOKEN_CACHE_DIR")
    if not cache or not (Path(cache) / _CACHE_FILE).is_file():
        return None
    try:
        import tiktoken
        return tiktoken.get_encoding("cl100k_base")
    except (ImportError, OSError, ValueError):
        return None


def estimate(body):
    # Count strings as the model sees them, without HTTP escaping of nested JSON.
    codec = tokenizer()
    def count(text):
        if codec is None:
            return math.ceil(len(text.encode("utf-8")) / 2)
        # Bound tokenizer work on unbroken strings and repeated punctuation.
        return sum(len(codec.encode_ordinary(text[i:i+4096])) for i in range(0, len(text), 4096))

    def wire(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

    total = 3
    for message in body.get("messages", []):
        content = message.get("content")
        if isinstance(content, str):
            total += count(content) + count(wire({k:v for k,v in message.items() if k!="content"})) + 4
        else:
            total += count(wire(message)) + 4
    return total + count(wire({k:v for k,v in body.items() if k!="messages"}))


@dataclass
class Budget:
    factor: float = 1.0
    rejected: int = 0
    expires: float = 0

    def limit(self):
        if self.rejected and time.monotonic() >= self.expires:
            self.rejected = 0
        return min(int(INPUT / self.factor), self.rejected or INPUT)

    def observe(self, estimated, actual):
        if estimated >= 1024 and isinstance(actual, int) and actual > 0:
            # A smaller actual count never increases the default soft ceiling.
            self.factor = max(1.0, min(2.0, self.factor * .75 + .25 * actual / estimated))

    def reject(self, estimated):
        # Use only explicit, substantial input rejections. Never learn from timeouts.
        if estimated >= 8192:
            self.rejected = min(self.limit(), int(estimated * .85))
            self.expires = time.monotonic() + 1800


def for_model(client):
    key = (client.endpoint, client.model)
    current = getattr(client, "_token_budget", None)
    if current is None or current[0] != key:
        current = client._token_budget = (key, Budget())
    return current[1]
