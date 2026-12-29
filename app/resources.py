"""Measures the memory and CPU used by this app and every browser process it starts."""

import threading
import time
from typing import Self

import psutil

MB = 1024 * 1024


class ResourceSampler:
    """Samples in a thread, because browser processes vanish before we could ask them at the end."""

    def __init__(self, interval: float = 0.25):
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._me = psutil.Process()
        self._cpu_at_start = self._cpu_of(self._me)
        self._cpu: dict[tuple[int, float], float] = {}
        self.peak_memory_mb = 0.0

    @staticmethod
    def _cpu_of(process: psutil.Process) -> float:
        times = process.cpu_times()
        return times.user + times.system

    @staticmethod
    def _memory_of(process: psutil.Process) -> int:
        # PSS splits shared memory fairly between processes. Adding up RSS would count
        # Chromium's shared pages once per process and overstate the total.
        full = process.memory_full_info()
        return getattr(full, "pss", 0) or full.rss

    def _sample(self) -> None:
        memory = 0
        for process in [self._me, *self._me.children(recursive=True)]:
            try:
                self._cpu[(process.pid, process.create_time())] = self._cpu_of(process)
                memory += self._memory_of(process)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self.peak_memory_mb = max(self.peak_memory_mb, memory / MB)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self._interval)

    @property
    def cpu_seconds(self) -> float:
        return max(0.0, sum(self._cpu.values()) - self._cpu_at_start)

    def __enter__(self) -> Self:
        self._started = time.monotonic()
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        self._thread.join()
        self._sample()
        self.wall_seconds = time.monotonic() - self._started
