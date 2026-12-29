"""Повторы с нарастающей паузой. Чистые функции без зависимостей."""

import time
from collections.abc import Callable


def retry(fn: Callable, *, attempts: int = 3, base_delay: float = 1.0, max_delay: float = 30.0,
          retry_on: tuple = (Exception,), sleep: Callable[[float], None] = time.sleep,
          on_retry: Callable[[int, Exception, float], None] | None = None):
    """Вызывает fn до attempts раз; пауза удваивается: base, 2*base, 4*base ... (до max_delay)."""
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except retry_on as exc:
            if attempt == attempts:
                raise
            delay = min(max_delay, base_delay * 2 ** (attempt - 1))
            if on_retry:
                on_retry(attempt, exc, delay)
            sleep(delay)


def next_delay(base: float, failures: int, cap: float = 3600.0) -> float:
    """Пауза воркера между циклами: при подряд идущих сбоях растёт, но не выше cap."""
    return base if failures <= 0 else min(cap, base * 2 ** failures)
