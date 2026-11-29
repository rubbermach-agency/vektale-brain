"""Deterministic action decomposition and scheduling primitives.

This module does not interpret natural language or perform model inference. It
turns caller-supplied structured actions into validated, dependency-ordered
timeline entries and reports the concrete local capabilities available.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import heapq
import math
from typing import Any, Iterable, Mapping


class PlanningError(ValueError):
    """Invalid action, dependency graph, or scheduling request."""


# Deliberately curated inventory. Each supported item maps to code that exists.
SUPPORTED_CAPABILITIES = (
    "structured_action_validation",
    "dependency_ordering",
    "deterministic_timeline_scheduling",
    "duration_and_gap_constraints",
    "resource_conflict_serialization",
    "parallel_independent_actions",
    "machine_readable_capability_introspection",
)
UNSUPPORTED_CAPABILITIES = (
    "natural_language_prompt_interpretation",
    "model_inference_or_llm_calls",
    "automatic_storyboard_generation",
    "semantic_action_recognition",
    "contact_aware_motion_planning",
    "physics_or_collision_resolution",
    "asset_search_or_network_access",
    "scene_ir_or_inkscript_compilation",
    "automatic_character_retargeting",
)


def introspect() -> dict[str, Any]:
    """Return a JSON-serializable, explicit account of this module's scope."""
    return {
        "module": "vektale.action_planning",
        "version": 1,
        "inference": False,
        "input_contract": "caller_supplied_structured_actions",
        "supported": list(SUPPORTED_CAPABILITIES),
        "unsupported": list(UNSUPPORTED_CAPABILITIES),
    }


@dataclass(frozen=True)
class Action:
    """A declarative action with optional predecessor IDs and shared resources."""
    id: str
    kind: str
    duration: float
    depends_on: tuple[str, ...] = ()
    resources: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict, compare=False)

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "Action":
        if not isinstance(row, Mapping):
            raise PlanningError("each action must be an object")
        ident, kind = row.get("id"), row.get("kind")
        if not isinstance(ident, str) or not ident.strip():
            raise PlanningError("action id must be a non-empty string")
        if not isinstance(kind, str) or not kind.strip():
            raise PlanningError(f"action {ident!r} kind must be a non-empty string")
        duration = row.get("duration")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 0:
            raise PlanningError(f"action {ident!r} duration must be finite and non-negative")
        deps = row.get("depends_on", ())
        resources = row.get("resources", ())
        for label, values in (("depends_on", deps), ("resources", resources)):
            if not isinstance(values, (list, tuple)) or any(not isinstance(x, str) or not x.strip() for x in values):
                raise PlanningError(f"action {ident!r} {label} must be a list of non-empty strings")
            if len(set(values)) != len(values):
                raise PlanningError(f"action {ident!r} {label} contains duplicates")
        metadata = row.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise PlanningError(f"action {ident!r} metadata must be an object")
        return cls(ident, kind, float(duration), tuple(deps), tuple(resources), dict(metadata))


def decompose_actions(rows: Iterable[Mapping[str, Any]]) -> list[Action]:
    """Validate action records; decomposition is caller-authored, not inferred."""
    actions = [Action.from_mapping({"id": row.id, "kind": row.kind, "duration": row.duration,
                                    "depends_on": row.depends_on, "resources": row.resources,
                                    "metadata": row.metadata}) if isinstance(row, Action)
               else Action.from_mapping(row) for row in rows]
    ids = [action.id for action in actions]
    if len(set(ids)) != len(ids):
        raise PlanningError("action ids must be unique")
    known = set(ids)
    for action in actions:
        unknown = set(action.depends_on) - known
        if unknown:
            raise PlanningError(f"action {action.id!r} depends on unknown actions: {sorted(unknown)}")
        if action.id in action.depends_on:
            raise PlanningError(f"action {action.id!r} cannot depend on itself")
    return actions


def schedule_actions(rows: Iterable[Mapping[str, Any] | Action], *, start_time: float = 0.0,
                     gap: float = 0.0, resource_gap: float = 0.0) -> list[dict[str, Any]]:
    """Schedule DAG actions as early as possible with deterministic tie breaks.

    Actions may overlap unless they share a resource. Dependencies constrain a
    successor's start to its predecessors' end plus ``gap``. Reuse of a resource
    is serialized with ``resource_gap``. Returned entries are ordered by
    (start, action ID), independent of input ordering.
    """
    def number(value: Any, name: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise PlanningError(f"{name} must be finite and non-negative")
        return float(value)
    origin, spacing, rspacing = number(start_time, "start_time"), number(gap, "gap"), number(resource_gap, "resource_gap")
    actions = decompose_actions(rows)
    by_id = {a.id: a for a in actions}
    successors: dict[str, list[str]] = {a.id: [] for a in actions}
    indegree = {a.id: len(a.depends_on) for a in actions}
    for action in actions:
        for predecessor in action.depends_on:
            successors[predecessor].append(action.id)
    ready = [ident for ident, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    finishes: dict[str, float] = {}
    reservations: dict[str, list[tuple[float, float]]] = {}
    scheduled: dict[str, dict[str, Any]] = {}
    while ready:
        ident = heapq.heappop(ready)
        action = by_id[ident]
        earliest = max([origin] + [finishes[p] + spacing for p in action.depends_on])
        start = earliest
        # Fill idle gaps rather than allowing an ID-sorted future reservation
        # to push unrelated ready actions unnecessarily to the end of a scene.
        while True:
            conflicts = [(a, b) for resource in action.resources
                         for a, b in reservations.get(resource, [])
                         if start < b and start + action.duration + rspacing > a]
            if not conflicts:
                break
            start = max(b for _, b in conflicts)
        end = start + action.duration
        scheduled[ident] = {"id": ident, "kind": action.kind, "start": start, "end": end,
                             "duration": action.duration, "depends_on": list(action.depends_on),
                             "resources": list(action.resources), "metadata": dict(action.metadata)}
        finishes[ident] = end
        for resource in action.resources:
            reservations.setdefault(resource, []).append((start, end + rspacing))
        for child in successors[ident]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)
    if len(scheduled) != len(actions):
        cyclic = sorted(ident for ident, degree in indegree.items() if degree)
        raise PlanningError(f"dependency cycle involving: {cyclic}")
    return sorted(scheduled.values(), key=lambda item: (item["start"], item["id"]))

