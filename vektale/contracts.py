"""Stable orchestration contracts. Implementations live in separate frontends/backends."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Feedback:
    ok: bool
    message: str
    diagnostics: tuple[str, ...] = ()
    metrics: dict[str, float] = field(default_factory=dict)


class PromptInterpreter(Protocol):
    def interpret(self, prompt: str) -> dict[str, Any]: ...


class StoryboardPlanner(Protocol):
    def plan(self, brief: dict[str, Any]) -> list[dict[str, Any]]: ...


class InkScriptGenerator(Protocol):
    def generate(self, storyboard: list[dict[str, Any]]) -> str: ...


class InkScriptValidator(Protocol):
    def validate_and_compile(self, source: str) -> tuple[dict[str, Any] | None, list[str]]: ...


class AssetSelector(Protocol):
    def select(self, description: str, style: str, available: list[str]) -> str | None: ...


class DirectionPlanner(Protocol):
    def direct_character(self, character_id: str, beat: dict[str, Any]) -> dict[str, Any]: ...
    def direct_camera(self, scene: dict[str, Any], beat: dict[str, Any]) -> dict[str, Any]: ...


class SceneRenderer(Protocol):
    def render_frame(self, scene_ir: dict[str, Any], time_seconds: float, output_path: str) -> Feedback: ...


class ExperienceStore(Protocol):
    def remember(self, kind: str, summary: str, payload: dict[str, Any] | None = None,
                 tags: list[str] | None = None) -> int: ...
    def recent(self, limit: int = 20, *, kind: str | None = None) -> list[dict[str, Any]]: ...


@dataclass
class DirectorResult:
    storyboard: list[dict[str, Any]]
    source: str
    scene_ir: dict[str, Any]
    diagnostics: list[str] = field(default_factory=list)
