"""Fixed-window rate limiting. Redis when configured (shared by all workers), otherwise per process."""

import logging
import threading
import time
from functools import lru_cache

import redis

from .config import get_settings
from .errors import TooManyRequests

log = logging.getLogger("wanger.ratelimit")


class MemoryCounter:
    def __init__(self) -> None:
        self._data: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, window: int) -> int:
        slot = int(time.time() // window)
        with self._lock:
            if len(self._data) > 50_000:
                self._data.clear()
            old_slot, count = self._data.get(key, (slot, 0))
            count = count + 1 if old_slot == slot else 1
            self._data[key] = (slot, count)
            return count


class RedisCounter:
    def __init__(self, url: str) -> None:
        self._redis = redis.Redis.from_url(url, socket_timeout=0.5)
        self._fallback = MemoryCounter()

    def hit(self, key: str, window: int) -> int:
        name = f"rl:{key}:{int(time.time() // window)}"
        try:
            pipe = self._redis.pipeline()
            pipe.incr(name)
            pipe.expire(name, window)
            return int(pipe.execute()[0])
        except redis.RedisError:
            log.warning("redis unavailable, limiting per process")
            return self._fallback.hit(key, window)


@lru_cache
def counter() -> MemoryCounter | RedisCounter:
    url = get_settings().redis_url
    return RedisCounter(url) if url else MemoryCounter()


def limit(key: str, maximum: int, window: int = 60) -> None:
    if get_settings().rate_limit_enabled and counter().hit(key, window) > maximum:
        raise TooManyRequests("Too many requests. Wait a moment and try again.", details={"retry_after": window})
