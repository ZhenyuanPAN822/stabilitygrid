"""Reverse-stress search using a deterministic severity bisection."""

from __future__ import annotations

import copy
from typing import Any, Dict, List


def _breached(result: Dict[str, Any], target_defaults: int, target_loss: float) -> bool:
    system = result["system"]
    default_hit = target_defaults > 0 and int(system["default_count"]) >= target_defaults
    loss_hit = target_loss > 0.0 and float(system["equity_loss_pct"]) >= target_loss
    return default_hit or loss_hit


def _summary(result: Dict[str, Any]) -> Dict[str, Any]:
    system = result["system"]
    return {
        "severity": result["scenario"]["severity"],
        "default_count": system["default_count"],
        "defaults": system["defaults"],
        "equity_loss_pct": system["equity_loss_pct"],
        "unresolved_liquidity_gap": system["unresolved_liquidity_gap"],
        "stability_index": system["stability_index"],
    }


def reverse_stress(
    institutions: List[Dict[str, Any]],
    exposures: List[Dict[str, Any]],
    scenario: Dict[str, Any],
    iterations: int = 24,
    grid_steps: int = 256,
) -> Dict[str, Any]:
    from .engine import simulate

    base = copy.deepcopy(scenario)
    target_defaults = max(0, int(base.get("reverse_target_defaults") or 0))
    target_loss = max(0.0, float(base.get("reverse_target_equity_loss_pct") or 0.0))
    search_high = max(0.01, float(base.get("reverse_max_severity") or 5.0))
    steps = max(16, min(int(grid_steps), 1024))
    samples = []
    breach_flags = []
    for index in range(steps + 1):
        severity = search_high * index / float(steps)
        candidate_scenario = copy.deepcopy(base)
        candidate_scenario["severity"] = severity
        candidate = simulate(institutions, exposures, candidate_scenario)
        samples.append(candidate)
        breach_flags.append(_breached(candidate, target_defaults, target_loss))

    intervals = []
    interval_start = None
    for index, breached in enumerate(breach_flags):
        severity = float(samples[index]["scenario"]["severity"])
        if breached and interval_start is None:
            interval_start = severity
        if not breached and interval_start is not None:
            intervals.append([interval_start, float(samples[index - 1]["scenario"]["severity"])])
            interval_start = None
    if interval_start is not None:
        intervals.append([interval_start, float(samples[-1]["scenario"]["severity"])])
    seen_breach = False
    non_monotonic = False
    for breached in breach_flags:
        if breached:
            seen_breach = True
        elif seen_breach:
            non_monotonic = True
            break

    try:
        first_index = breach_flags.index(True)
    except ValueError:
        first_index = -1
    common = {
        "searched_range": [0.0, search_high],
        "target": {"defaults": target_defaults, "equity_loss_pct": target_loss},
        "grid_steps": steps,
        "grid_resolution": round(search_high / float(steps), 10),
        "non_monotonic": non_monotonic,
        "sampled_breach_intervals": intervals,
    }
    if first_index < 0:
        return {
            **common,
            "found": False,
            "threshold_severity": None,
            "message": "No configured reverse-stress target was observed on the full search grid.",
            "last_safe": _summary(samples[-1]),
            "first_breach": None,
            "binding_institutions": [],
            "iterations": 0,
        }

    if first_index == 0:
        first = samples[0]
        binding = list(first["system"]["defaults"])
        if not binding:
            ordered = sorted(first["institutions"], key=lambda item: (item["capital_ratio"], item["id"]))
            binding = [item["id"] for item in ordered[:3]]
        triggered_by = []
        if target_defaults > 0 and first["system"]["default_count"] >= target_defaults:
            triggered_by.append("default_count")
        if target_loss > 0 and first["system"]["equity_loss_pct"] >= target_loss:
            triggered_by.append("system_equity_loss")
        return {
            **common,
            "found": True,
            "threshold_severity": 0.0,
            "triggered_by": triggered_by,
            "last_safe": None,
            "first_breach": _summary(first),
            "binding_institutions": binding,
            "iterations": 0,
            "precision": 0.0,
            "baseline_breached": True,
        }

    low_result = samples[first_index - 1]
    high_result = samples[first_index]
    low = float(low_result["scenario"]["severity"])
    high = float(high_result["scenario"]["severity"])
    pass_count = max(1, min(int(iterations), 50))
    for _ in range(pass_count):
        midpoint = (low + high) / 2.0
        candidate_scenario = copy.deepcopy(base)
        candidate_scenario["severity"] = midpoint
        candidate = simulate(institutions, exposures, candidate_scenario)
        if _breached(candidate, target_defaults, target_loss):
            high = midpoint
            high_result = candidate
        else:
            low = midpoint
            low_result = candidate
    binding = list(high_result["system"]["defaults"])
    if not binding:
        ordered = sorted(high_result["institutions"], key=lambda item: (item["capital_ratio"], item["id"]))
        binding = [item["id"] for item in ordered[:3]]
    triggered_by = []
    if target_defaults > 0 and high_result["system"]["default_count"] >= target_defaults:
        triggered_by.append("default_count")
    if target_loss > 0 and high_result["system"]["equity_loss_pct"] >= target_loss:
        triggered_by.append("system_equity_loss")
    return {
        **common,
        "found": True,
        "threshold_severity": round(high, 6),
        "triggered_by": triggered_by,
        "last_safe": _summary(low_result),
        "first_breach": _summary(high_result),
        "binding_institutions": binding,
        "iterations": pass_count,
        "precision": round(high - low, 8),
        "baseline_breached": False,
    }
