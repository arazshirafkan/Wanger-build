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


    def peek(self, key: str, window: int) -> int:
        slot, count = self._data.get(key, (0, 0))
        return count if slot == int(time.time() // window) else 0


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


    def peek(self, key: str, window: int) -> int:
        try:
            return int(self._redis.get(f"rl:{key}:{int(time.time() // window)}") or 0)
        except redis.RedisError:
            return self._fallback.peek(key, window)


@lru_cache
def counter() -> MemoryCounter | RedisCounter:
    url = get_settings().redis_url
    return RedisCounter(url) if url else MemoryCounter()


def limit(key: str, maximum: int, window: int = 60) -> None:
    if get_settings().rate_limit_enabled and counter().hit(key, window) > maximum:
        raise TooManyRequests("Too many requests. Wait a moment and try again.", details={"retry_after": window})


def refuse_after(key: str, failures: int, window: int) -> None:
    """Refuse once ``failures`` were recorded with :func:`failed`. Looking does not count."""
    if get_settings().rate_limit_enabled and counter().peek(key, window) >= failures:
        raise TooManyRequests("Too many requests. Wait a moment and try again.", details={"retry_after": window})


def failed(key: str, window: int) -> None:
    if get_settings().rate_limit_enabled:
        counter().hit(key, window)
