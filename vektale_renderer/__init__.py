"""Dependency-free SVG rendering and animation helpers for Vektale Scene IR."""

from .renderer import Renderer, RenderError, sample_value, render_frame, render_sequence

__all__ = ["Renderer", "RenderError", "sample_value", "render_frame", "render_sequence"]
