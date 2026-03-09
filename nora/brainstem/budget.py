from __future__ import annotations

import time
import logging

logger = logging.getLogger(__name__)


class BudgetManager:
    """Enforces loop, time, and iteration budgets to prevent runaway processing."""

    def __init__(self, max_loops: int = 12, timeout_seconds: int = 320):
        self.max_loops = max_loops
        self.timeout_seconds = timeout_seconds
        self._start_time: float = 0
        self._loop_count: int = 0

    def start(self):
        self._start_time = time.monotonic()
        self._loop_count = 0

    def tick(self) -> bool:
        """Increment loop counter and check if we're within budget.
        Returns True if we can continue, False if budget exhausted."""
        self._loop_count += 1

        if self._loop_count > self.max_loops:
            logger.warning("Loop budget exhausted (%d/%d)", self._loop_count, self.max_loops)
            return False

        elapsed = time.monotonic() - self._start_time
        if elapsed > self.timeout_seconds:
            logger.warning("Time budget exhausted (%.1fs/%.1fs)", elapsed, self.timeout_seconds)
            return False

        return True

    @property
    def loops_remaining(self) -> int:
        return max(0, self.max_loops - self._loop_count)

    @property
    def time_remaining(self) -> float:
        return max(0, self.timeout_seconds - (time.monotonic() - self._start_time))
