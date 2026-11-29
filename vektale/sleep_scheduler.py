"""Deterministic, conservative SLEEP stage/resource scheduling.

This module creates an execution plan, not a process supervisor. It uses host
CPU, RAM and free-disk observations where available, labels missing values as
unknown, and serializes memory-heavy stages so local inference and rendering do
not compete. Thermal and battery policy are intentionally not fabricated.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class HostResources:
    cpu_count: int | None
    total_memory_bytes: int | None
    available_memory_bytes: int | None
    free_storage_bytes: int | None
    thermal_state: str = "unknown"
    battery_state: str = "unknown"


def inspect_host(path: str | os.PathLike[str] = ".") -> HostResources:
    """Read best-effort local resource facts without adding dependencies."""
    cpu = os.cpu_count()
    total = available = None
    try:
        import psutil  # optional, never required for scheduling
        memory = psutil.virtual_memory()
        total, available = int(memory.total), int(memory.available)
    except (ImportError, OSError, AttributeError):
        pass
    try:
        free = int(shutil.disk_usage(path).free)
    except OSError:
        free = None
    return HostResources(cpu, total, available, free)


def resource_profile(resources: HostResources | None = None) -> dict[str, Any]:
    """Return JSON-ready observed limits and a conservative worker budget."""
    host = resources or inspect_host()
    cpu_workers = max(1, min(2, host.cpu_count or 1))
    if host.available_memory_bytes is None:
        memory_workers = 1
        memory_status = "unknown; conservative single worker"
    else:
        # Reserve at least 1 GiB and half of currently available RAM.
        memory_workers = max(1, min(2, host.available_memory_bytes // (2 * 1024**3)))
        memory_status = "observed"
    return {
        "cpu_count": host.cpu_count,
        "total_memory_bytes": host.total_memory_bytes,
        "available_memory_bytes": host.available_memory_bytes,
        "free_storage_bytes": host.free_storage_bytes,
        "thermal_state": host.thermal_state,
        "battery_state": host.battery_state,
        "worker_budget": int(min(cpu_workers, memory_workers)),
        "memory_status": memory_status,
    }


def schedule_stages(stages: Iterable[Mapping[str, Any]], *, resources: HostResources | None = None) -> list[dict[str, Any]]:
    """Order named stages and enforce declared resource exclusions.

    Each stage has unique ``id``, optional ``depends_on`` and ``resources``.
    A stage is emitted only after its dependencies. Shared exclusive resources
    are serialized deterministically. For prompt generation the recommended
    model is to assign inference and rendering the same ``memory-heavy`` label,
    releasing the model before render starts.
    """
    rows = list(stages)
    by_id: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        ident = row.get("id")
        if not isinstance(ident, str) or not ident.strip() or ident in by_id:
            raise ValueError("stage ids must be unique non-empty strings")
        by_id[ident] = row
        for key in ("depends_on", "resources"):
            values = row.get(key, [])
            if not isinstance(values, (list, tuple)) or any(not isinstance(x, str) or not x.strip() for x in values):
                raise ValueError(f"stage {ident!r} {key} must be non-empty strings")
            if len(set(values)) != len(values):
                raise ValueError(f"stage {ident!r} {key} contains duplicates")
    for ident, row in by_id.items():
        unknown = set(row.get("depends_on", [])) - by_id.keys()
        if unknown:
            raise ValueError(f"stage {ident!r} has unknown dependencies: {sorted(unknown)}")
    pending = set(by_id)
    done: set[str] = set()
    result = []
    # This is a serial execution plan: resource constraints are unambiguous,
    # and the caller can execute each stage to completion before advancing.
    while pending:
        eligible = sorted(i for i in pending if set(by_id[i].get("depends_on", [])) <= done)
        if not eligible:
            raise ValueError(f"stage dependency cycle involving: {sorted(pending)}")
        occupied_resources = set(by_id[eligible[0]].get("resources", []))
        for candidate in eligible[1:]:
            wanted = set(by_id[candidate].get("resources", []))
            if wanted.isdisjoint(occupied_resources):
                selected = candidate
                break
        else:
            selected = eligible[0]
        ident = selected
        row = by_id[ident]
        result.append({"id": ident, "resources": list(row.get("resources", [])),
                       "depends_on": list(row.get("depends_on", [])), "execution": "sequential"})
        done.add(ident)
        pending.remove(ident)
    return result


def generation_stages(*, synthesize_narration: bool, render: bool, memory_enabled: bool = True) -> list[dict[str, Any]]:
    """Describe the current CLI's real stages and their exclusive resources."""
    stages = ([{"id": "experience_retrieval", "resources": ["storage"]}] if memory_enabled else []) + [
        {"id": "model_inference", "depends_on": ["experience_retrieval"] if memory_enabled else [], "resources": ["model", "memory-heavy"]},
        {"id": "scene_compile_validate", "depends_on": ["model_inference"], "resources": ["cpu"]},
    ]
    previous = "scene_compile_validate"
    if synthesize_narration:
        stages.append({"id": "speech_synthesis", "depends_on": [previous], "resources": ["speech", "memory-heavy"]})
        previous = "speech_synthesis"
    if render:
        stages.append({"id": "render_encode", "depends_on": [previous], "resources": ["renderer", "memory-heavy", "storage"]})
    return schedule_stages(stages)
