"""Bounded serial generation jobs, independent of generation and export code.

Callbacks return JSON artifacts and must poll context.check_cancelled() during
long operations. Successful artifacts are committed before the job checkpoint,
so a process death between those writes does not repeat successful inference.
Cache provenance MUST include model identity/digest, prompt, sampling settings,
code/schema version and any retrieved memory that can affect the result.

This is a single-host, local-filesystem runner, not a distributed scheduler.
Cancellation is cooperative and cannot preempt a hung native/model call.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import threading
from typing import Any, Callable, Mapping

from .sleep_scheduler import schedule_stages


class JobCancelled(RuntimeError):
    pass


class JobBusy(RuntimeError):
    pass


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value)).hexdigest()


def _atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + ".tmp")
    with temp.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


@contextmanager
def _lock(path: Path):
    """Kernel lock is automatically released even after hard process death."""
    try:
        stream = path.open("a+b")
    except OSError as exc:
        # Windows denies a second handle to a byte-range-locked file before
        # msvcrt.locking can return its normal lock conflict code.
        raise JobBusy(str(path)) from exc
    with stream:
        try:
            stream.seek(0)
            if not stream.read(1):
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
        except OSError as exc:
            raise JobBusy(str(path)) from exc
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise JobBusy(str(path)) from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@dataclass(frozen=True)
class GenerationStage:
    id: str
    run: Callable[["StageContext", Mapping[str, Any]], Any]
    provenance: Mapping[str, Any]
    depends_on: tuple[str, ...] = ()
    resources: tuple[str, ...] = ()
    # Called in finally, including failure and cancellation, before next stage.
    release: Callable[[], None] | None = None


@dataclass
class StageContext:
    job: "GenerationJob"
    stage_id: str

    def check_cancelled(self) -> None:
        if self.job.cancel_path.exists():
            raise JobCancelled(self.stage_id)


class GenerationJob:
    """Resume by re-opening the same directory and supplying the same stages.

    All operations are serial under an OS lock. Cache is job-local and bounded
    by max_cache_bytes, artifact size and stage count. No eviction silently
    destroys expensive results. Callers explicitly archive/remove old job dirs.
    """
    def __init__(self, directory: str | Path, *, max_stages: int = 32,
                 max_attempts: int = 3, max_artifact_bytes: int = 16 * 1024**2,
                 max_cache_bytes: int = 128 * 1024**2):
        if min(max_stages, max_attempts, max_artifact_bytes, max_cache_bytes) < 1:
            raise ValueError("job bounds must be positive")
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.cache = self.directory / "artifacts"
        self.cache.mkdir(exist_ok=True)
        self.cancel_path = self.directory / "cancel.requested"
        self.max_stages, self.max_attempts = max_stages, max_attempts
        self.max_artifact_bytes, self.max_cache_bytes = max_artifact_bytes, max_cache_bytes

    def cancel(self) -> None:
        self.cancel_path.touch()

    def resume(self) -> None:
        """Explicitly clear a persistent cancellation request."""
        with _lock(self.directory / "runner.lock"):
            self.cancel_path.unlink(missing_ok=True)

    def status(self) -> dict[str, Any]:
        path = self.directory / "job.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else {"state": "new", "stages": {}}

    def _save(self, state: dict[str, Any]) -> None:
        _atomic(self.directory / "job.json", _json(state))

    def run(self, stages: list[GenerationStage]) -> dict[str, Any]:
        if len(stages) > self.max_stages:
            raise ValueError("stage count exceeds bound")
        plan = schedule_stages([{"id": s.id, "depends_on": s.depends_on,
                                 "resources": s.resources} for s in stages])
        by_id = {s.id: s for s in stages}
        with _lock(self.directory / "runner.lock"):
            state = self.status()
            state["stages"] = {k: v for k, v in state["stages"].items() if k in by_id}
            state.pop("error", None)
            state["state"] = "running"
            outputs: dict[str, Any] = {}
            hashes: dict[str, str] = {}
            try:
                for row in plan:
                    stage = by_id[row["id"]]
                    context = StageContext(self, stage.id)
                    context.check_cancelled()
                    key = _digest({"schema": 1, "stage": stage.id, "provenance": stage.provenance,
                                   "dependencies": {d: hashes[d] for d in stage.depends_on}})
                    artifact = self.cache / (key + ".json")
                    previous = state["stages"].get(stage.id, {})
                    attempts = previous.get("attempts", 0) if previous.get("key") == key else 0
                    cached = False
                    if artifact.exists():
                        if artifact.stat().st_size > self.max_artifact_bytes:
                            raise ValueError("cached artifact exceeds bound")
                        envelope = json.loads(artifact.read_text("utf-8"))
                        if (envelope.get("key") != key
                                or envelope.get("sha256") != _digest(envelope.get("value"))
                                or _digest({"schema": 1, "stage": stage.id,
                                            "provenance": envelope.get("provenance"),
                                            "dependencies": envelope.get("dependencies")}) != key):
                            raise ValueError("artifact integrity mismatch")
                        value = envelope["value"]
                        cached = True
                    else:
                        if attempts >= self.max_attempts:
                            raise RuntimeError(f"stage {stage.id} exhausted retry bound")
                        state["stages"][stage.id] = {"key": key, "state": "running", "attempts": attempts + 1}
                        self._save(state)
                        try:
                            value = stage.run(context, {d: outputs[d] for d in stage.depends_on})
                            data = _json({"key": key, "sha256": _digest(value), "value": value,
                                          "provenance": stage.provenance,
                                          "dependencies": {d: hashes[d] for d in stage.depends_on}})
                            if len(data) > self.max_artifact_bytes:
                                raise ValueError("artifact exceeds bound")
                            used = sum(p.stat().st_size for p in self.cache.glob("*.json"))
                            if used + len(data) > self.max_cache_bytes:
                                raise ValueError("job cache exceeds bound")
                            _atomic(artifact, data)
                        finally:
                            if stage.release is not None:
                                stage.release()
                    outputs[stage.id] = value
                    hashes[stage.id] = _digest({"key": key, "value": value})
                    state["stages"][stage.id] = {"key": key, "state": "completed", "attempts": attempts if cached else attempts + 1,
                                                 "cache_hit": cached, "sha256": hashes[stage.id]}
                    self._save(state)
                    context.check_cancelled()
                state["state"] = "completed"
                self._save(state)
                return outputs
            except BaseException as exc:
                state["state"] = "cancelled" if isinstance(exc, JobCancelled) else "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed"
                state["error"] = type(exc).__name__
                self._save(state)
                raise


_guard_lock = threading.Lock()


@contextmanager
def loopback_only_python_network():
    """Test-only Python socket guard. Allows numeric loopback and localhost.

    Process-global monkeypatch, not an OS security boundary. Use in an isolated
    test process without concurrent networking. Native libraries, child
    processes, existing sockets and direct syscalls can bypass this guard.
    It does not change machine-wide networking. No DNS lookup is allowed for
    external names, including names that might resolve to loopback.
    """
    if not _guard_lock.acquire(blocking=False):
        raise RuntimeError("network guard is already active")
    try:
        original_connect = socket.socket.connect
        original_connect_ex = socket.socket.connect_ex
        original_getaddrinfo = socket.getaddrinfo
        original_sendto = socket.socket.sendto

        def allowed(host):
            if host == "localhost":
                return True
            try:
                return ipaddress.ip_address(host).is_loopback
            except (ValueError, TypeError):
                return False

        def check(address):
            if not isinstance(address, tuple) or not allowed(address[0]):
                raise PermissionError("offline Python guard blocked non-loopback network")

        def connect(sock, address):
            check(address)
            return original_connect(sock, address)

        def connect_ex(sock, address):
            check(address)
            return original_connect_ex(sock, address)

        def getaddrinfo(host, *args, **kwargs):
            if not allowed(host):
                raise PermissionError("offline Python guard blocked external DNS")
            return original_getaddrinfo(host, *args, **kwargs)

        def sendto(sock, data, *args):
            check(args[-1])
            return original_sendto(sock, data, *args)

        socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
        socket.getaddrinfo, socket.socket.sendto = getaddrinfo, sendto
        try:
            yield
        finally:
            socket.socket.connect, socket.socket.connect_ex = original_connect, original_connect_ex
            socket.getaddrinfo, socket.socket.sendto = original_getaddrinfo, original_sendto
    finally:
        _guard_lock.release()
