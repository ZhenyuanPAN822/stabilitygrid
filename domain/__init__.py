"""Deterministic financial-system stress engine used by StabilityGrid."""

from .engine import run_analysis
from .ingest import parse_bundle

__all__ = ["parse_bundle", "run_analysis"]
