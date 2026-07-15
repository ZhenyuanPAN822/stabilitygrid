"""Offline AI explainer that never recalculates StabilityGrid outputs."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List


MARKER = "STABILITYGRID_STRUCTURED_RESULT_JSON:"


def is_mock(base_url: Any, api_key: Any, force_mock: bool = False) -> bool:
    return bool(force_mock or str(base_url or "").lower().startswith("mock://") or str(api_key or "").lower() == "mock")


def _extract(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = "\n".join(str(item.get("content") or "") for item in messages if isinstance(item, dict))
    start = text.rfind(MARKER)
    if start < 0:
        return {}
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start + len(MARKER):].strip())
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}


def complete(payload: Dict[str, Any]) -> Dict[str, Any]:
    bundle = _extract(payload.get("messages") or [])
    result = bundle.get("result") or {}
    system = result.get("system") or {}
    scenario = result.get("scenario") or {}
    reverse = bundle.get("reverse_stress") or {}
    critical = ((result.get("network") or {}).get("critical_nodes") or [])
    actions = ((bundle.get("system_action_plan") or {}).get("actions") or [])
    defaults = system.get("defaults") or []
    capital_breaches = system.get("capital_breaches") or []
    currency = str(scenario.get("currency") or "units")
    notes = bundle.get("qualitative_notes") or []
    narrative = {
        "headline": (
            "%d institutions default in the modeled cascade; activate the recorded system response." % len(defaults)
            if defaults else
            "No modeled defaults; preserve buffers and monitor the nearest reverse-stress boundary."
        ),
        "system_readout": [
            "The deterministic engine reports a stability index of %.2f/100 and system equity loss of %.2f%%." % (float(system.get("stability_index") or 0.0), float(system.get("equity_loss_pct") or 0.0) * 100.0),
            "Direct losses are amplified %.2fx after counterparty and fire-sale channels." % float(system.get("loss_amplification") or 0.0),
            "Residual liquidity gap is %.2f %s; modeled defaults are %s." % (float(system.get("unresolved_liquidity_gap") or 0.0), currency, ", ".join(defaults) or "none"),
        ],
        "contagion_path": (
            "The default timeline runs through %d cascade rounds. Inspect each recorded edge event before assigning causality." % int(system.get("cascade_rounds") or 0)
        ),
        "critical_nodes": [
            "%s ranks highly because of combined asset share, bilateral lending/borrowing, and transmission rank; this is not a failure probability." % item.get("id")
            for item in critical[:3]
        ],
        "reverse_stress": (
            "The configured target first binds at %.3fx severity; the last-safe and first-breach states bracket that threshold." % float(reverse.get("threshold_severity") or 0.0)
            if reverse.get("found") else str(reverse.get("message") or "No target breach was found in range.")
        ),
        "action_readout": ["%s — %s" % (item.get("id"), item.get("next_step")) for item in actions[:4]],
        "qualitative_context": [str(item) for item in notes[:8]],
        "challenge_questions": [
            "Which bilateral exposures or committed facilities are missing from the uploaded network?",
            "Which runoff, haircut, or LGD assumption has the weakest observed evidence?",
            "What management action could occur before the first cascade round, and is it operationally executable?",
        ],
        "boundary": "This explanation only interprets saved structured outputs and qualitative notes. It does not recalculate, forecast, or recommend securities transactions.",
        "flags": {"defaults": defaults, "capital_breaches": capital_breaches},
    }
    content = json.dumps(narrative, ensure_ascii=False)
    source_text = json.dumps(bundle, ensure_ascii=False)
    prompt_tokens = max(1, len(source_text) // 4)
    completion_tokens = max(1, len(content) // 4)
    return {
        "id": "mock-%d" % int(time.time() * 1000), "model": payload.get("model") or "stabilitygrid-mock",
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
        "_mock": True,
    }
