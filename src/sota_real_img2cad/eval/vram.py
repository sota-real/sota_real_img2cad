"""采样 nvidia-smi 的整卡显存占用（整卡口径，含其他进程；与基线一起报告）。"""

from __future__ import annotations

import subprocess
import threading


def used_gb() -> float:
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip().splitlines()[0]) / 1024
    except (ValueError, IndexError):
        return 0.0


class VramSampler:
    def __init__(self, interval: float = 0.5):
        self.interval = interval
        self.peak_gb = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.peak_gb = max(self.peak_gb, used_gb())
            self._stop.wait(self.interval)

    def start(self) -> None:
        self.peak_gb = used_gb()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
