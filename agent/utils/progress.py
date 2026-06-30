from __future__ import annotations

"""Lightweight terminal progress bar with ETA — no external dependencies."""

import shutil
import sys
import time
from typing import Any


def _format_time(seconds: float) -> str:
    """Format seconds as human-readable duration."""
    if seconds < 60:
        return f"{seconds:.0f}s"
    elif seconds < 3600:
        m, s = divmod(int(seconds), 60)
        return f"{m}m{s:02d}s"
    else:
        h, rem = divmod(int(seconds), 3600)
        m, s = divmod(rem, 60)
        return f"{h}h{m:02d}m{s:02d}s"


class ProgressBar:
    """A minimal terminal progress bar with ETA.

    Usage::

        pbar = ProgressBar(total=100, desc="Parsing files", unit="files")
        for item in items:
            process(item)
            pbar.update()
        pbar.close()

    Output::

        Parsing files ████████░░░░░░░░░░░  42/100 (42%) │ 3.2 files/s │ ETA 18s
    """

    def __init__(
        self,
        total: int,
        desc: str = "",
        width: int = 30,
        unit: str = "it",
        file: Any = None,
    ) -> None:
        self.total = max(total, 1)
        self.desc = desc
        self.width = width
        self.unit = unit
        self.file = file or sys.stderr
        self._n: int = 0
        self._started: float = time.monotonic()
        self._last_update: float = 0.0  # for rate-limiting updates
        self._closed: bool = False
        # Force first render
        self._render()

    @property
    def n(self) -> int:
        return self._n

    def update(self, n: int = 1) -> None:
        """Increment the counter by *n* and re-render."""
        self._n += n
        # Rate-limit: max ~10 renders per second
        now = time.monotonic()
        if now - self._last_update < 0.1 and self._n < self.total:
            return
        self._last_update = now
        self._render()

    def set_postfix(self, **kwargs: Any) -> None:
        """Set trailing info fields — ignored by this minimal bar.

        (Compatibility stub for future use; callers can pass extra info
        via the *desc* string directly.)
        """
        pass

    def _render(self) -> None:
        if self._closed:
            return

        n = min(self._n, self.total)
        elapsed = time.monotonic() - self._started

        # Bar
        filled = int(self.width * n / self.total) if self.total else 0
        bar = "█" * filled + "░" * (self.width - filled)

        # Percentage
        pct = n * 100 // self.total if self.total else 100

        # Rate
        rate_str = ""
        if elapsed > 0 and n > 0:
            rate = n / elapsed
            if rate >= 10:
                rate_str = f"{rate:.0f} {self.unit}/s │ "
            elif rate >= 1:
                rate_str = f"{rate:.1f} {self.unit}/s │ "
            else:
                rate_str = f"{rate:.2f} {self.unit}/s │ "

        # ETA
        eta_str = ""
        if n > 0 and n < self.total:
            eta = (elapsed / n) * (self.total - n)
            eta_str = f"ETA {_format_time(eta)}"

        # Build line
        prefix = f"{self.desc} " if self.desc else ""
        line = f"\r{prefix}{bar}  {n}/{self.total} ({pct}%) │ {rate_str}{eta_str}"

        # Pad to clear previous line
        term_width = shutil.get_terminal_size((120, 24)).columns
        line = line.ljust(min(len(line) + 10, term_width))

        self.file.write(line)
        self.file.flush()

    def close(self) -> None:
        """Finish the bar — print 100% and elapsed time."""
        if self._closed:
            return
        self._closed = True
        self._n = self.total
        elapsed = time.monotonic() - self._started

        filled = self.width
        bar = "█" * filled
        prefix = f"{self.desc} " if self.desc else ""
        line = f"\r{prefix}{bar}  {self.total}/{self.total} (100%) │ {_format_time(elapsed)}"

        term_width = shutil.get_terminal_size((120, 24)).columns
        line = line.ljust(min(len(line) + 10, term_width))

        self.file.write(line + "\n")
        self.file.flush()


def elapsed_string(start: float) -> str:
    """Return a formatted elapsed-time string since *start* (monotonic seconds)."""
    return _format_time(time.monotonic() - start)


def timed_stage(desc: str) -> tuple[str, float]:
    """Return ``(desc, monotonic_timestamp)`` for use with ``end_stage()``."""
    return (desc, time.monotonic())


def end_stage(stage: tuple[str, float]) -> str:
    """Return a string like ``"Phase 1: 190 files parsed in 4m32s (12.6 files/s)\"``."""
    desc, start = stage
    elapsed = time.monotonic() - start
    return f"{desc} in {_format_time(elapsed)}"
