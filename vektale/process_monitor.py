"""Optional best-effort process-tree sampler for measured exports."""
from __future__ import annotations

import os
from urllib.parse import urlsplit
import threading
from typing import Any


class ProcessTreeSampler:
    """Sample the current Python process and recursive descendants.

    This is opt-in and requires optional psutil. CPU time is cumulative user+system
    time deduplicated by PID. RSS is the maximum sampled sum of resident memory across
    the visible process tree, not a synchronized peak and may double-count shared pages.
    """

    def __init__(self, interval: float = 0.05, *, ollama_url: str | None = None):
        if interval <= 0:
            raise ValueError("sampling interval must be positive")
        self.interval = interval
        # Only loopback host/port are retained. Never inspect or record process
        # command lines, environment, prompts, paths, or model names.
        self._ollama_endpoint = _loopback_endpoint(ollama_url) if ollama_url else None
        self._psutil: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cpu_by_pid: dict[int, tuple[float, float]] = {}
        self._peak_rss_bytes: int | None = None
        self._samples = 0
        self._error: str | None = None

    def _sample(self) -> None:
        try:
            root = self._psutil.Process(os.getpid())
            while not self._stop.is_set():
                processes = [root]
                try:
                    processes.extend(root.children(recursive=True))
                except (self._psutil.Error, OSError):
                    pass
                if self._ollama_endpoint:
                    try:
                        for connection in self._psutil.net_connections(kind="inet"):
                            if (connection.status == self._psutil.CONN_LISTEN and connection.laddr and
                                    _address_matches(connection.laddr, self._ollama_endpoint)):
                                try:
                                    listener = self._psutil.Process(connection.pid)
                                    processes.append(listener)
                                    # Ollama commonly delegates inference to short-lived
                                    # runner children. Include visible descendants so this
                                    # opt-in sample is closer to full inference memory.
                                    processes.extend(listener.children(recursive=True))
                                except (self._psutil.Error, OSError):
                                    pass
                    except (self._psutil.Error, OSError, AttributeError):
                        pass
                tree_rss = 0
                current_cpu: dict[int, tuple[float, float]] = {}
                for proc in processes:
                    try:
                        if proc.pid in current_cpu or not proc.is_running():
                            continue
                        times = proc.cpu_times()
                        current_cpu[proc.pid] = (times.user, times.system)
                        tree_rss += proc.memory_info().rss
                        self._samples += 1
                    except (self._psutil.Error, OSError):
                        continue
                self._cpu_by_pid.update(current_cpu)
                self._peak_rss_bytes = max(self._peak_rss_bytes or 0, tree_rss)
                self._stop.wait(self.interval)
        except Exception as exc:
            self._error = type(exc).__name__

    def start(self) -> bool:
        try:
            import psutil
            self._psutil = psutil
            self._thread = threading.Thread(target=self._sample, name="vektale-process-sampler", daemon=True)
            self._thread.start()
            return True
        except ImportError:
            return False

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval * 4))
        if self._thread is None:
            return {"available": False, "reason": "psutil is not installed"}
        if self._error:
            return {"available": False, "reason": self._error}
        return {
            "available": self._samples > 0,
            "sample_count": self._samples,
            "tree_cpu_seconds_sampled": sum(user + system for user, system in self._cpu_by_pid.values()) if self._samples else None,
            "tree_peak_rss_bytes_sampled": self._peak_rss_bytes,
            "sampling_interval_seconds": self.interval,
            "method": "periodic process and recursive-child samples; optional loopback Ollama listener lookup; cumulative CPU times deduplicated by PID; best effort",
            "limitations": [
                "Short-lived children may be missed between samples.",
                "RSS is a sampled sum and can double-count shared pages.",
                "Exited or inaccessible processes may be omitted; PID reuse can affect CPU deduplication.",
            ],
        }


def _loopback_endpoint(url: str) -> tuple[str, int]:
    """Return a validated loopback endpoint or reject non-local Ollama URLs."""
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme != "http" or host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("process sampling only supports a loopback Ollama URL")
    return host, parsed.port or 80


def _address_matches(address: Any, endpoint: tuple[str, int]) -> bool:
    try:
        host, port = address.ip, address.port
    except AttributeError:
        try:
            host, port = address[0], address[1]
        except (TypeError, IndexError):
            return False
    return port == endpoint[1] and (host == endpoint[0] or endpoint[0] == "localhost" and host in {"127.0.0.1", "::1"})
