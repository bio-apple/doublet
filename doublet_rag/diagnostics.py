"""Lightweight latency accounting for one question."""

from __future__ import annotations

import time
from contextlib import contextmanager


class StepTimer:
    def __init__(self) -> None:
        self.steps: dict[str, float] = {}

    @contextmanager
    def track(self, name: str):
        start = time.perf_counter()
        yield
        self.steps[name] = round((time.perf_counter() - start) * 1000, 1)