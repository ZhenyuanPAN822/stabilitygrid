"""Action-plan and decision-record generation from deterministic outputs."""

from __future__ import annotations

import datetime as _datetime
from typing import Any, Dict, List


def _action(action_id: str, priority: int, title: str, owner: str, trigger: str, rationale: str, next_step: str, reversal: str) -> Dict[str, Any]:
    return {
        "id": action_id,
        "priority": priority,
        "title": title,
        "owner": owner,
        "trigger": trigger,
        "rationale": rationale,
        "next_step": next_step,
        "reversal_condition": reversal,
    }


def build_outputs(imported: Dict[str, Any], result: Dict[str, Any], reverse: Dict[str, Any]) -> Dict[str, Any]:
    system = result["system"]
    rows = result["institutions"]
    actions = []  # type: List[Dict[str, Any]]
    default_rows = [item for item in rows if item["defaulted"]]
    liquidity_rows = sorted(
        [item for item in rows if not item["defaulted"] and (item["liquidity_gap"] > 0.000001 or item["liquidity_ratio"] < 1.0)],
        key=lambda item: (item["liquidity_ratio"], -item["liquidity_gap"]),
    )
    capital_rows = sorted([item for item in rows if item["capital_ratio"] < result["scenario"]["capital_threshold"]], key=lambda item: item["capital_ratio"])
    critical = result["network"]["critical_nodes"]

    if system.get("cascade_truncated"):
        pending = ", ".join(system.get("unprocessed_defaults") or []) or "new terminal-round defaults"
        actions.append(_action(
            "SG-ACT-06", 1, "Complete the contagion horizon before relying on totals", "Model risk / financial-stability unit",
            "Cascade hit max_rounds with unprocessed sources: %s" % pending,
            "Credit and funding effects from the terminal default set were not propagated, so reported system loss is a lower-bound partial result.",
            "Increase max_rounds, rerun to convergence, and compare the completed loss/default path before executing model-driven actions.",
            "Close only when cascade_converged is true and unprocessed_defaults is empty.",
        ))
    if default_rows:
        names = ", ".join(item["name"] for item in default_rows[:4])
        actions.append(_action(
            "SG-ACT-01", 1 if not actions else 2, "Activate resolution and continuity cells", "Resolution authority / COO",
            "%d modeled defaults across %d cascade rounds" % (len(default_rows), system["cascade_rounds"]),
            "The deterministic cascade marks %s as defaulted; bilateral credit and funding channels can transmit disruption." % names,
            "Confirm critical services, bridge-transfer options, payment access, and same-day communication owners for each modeled default.",
            "Stand down only after verified capital and committed liquidity remove every modeled default condition.",
        ))
    if liquidity_rows:
        top = liquidity_rows[0]
        actions.append(_action(
            "SG-ACT-02", 1 if not actions else 2, "Pre-position contingent liquidity", "Treasury / central-bank operations",
            "Lowest surviving liquidity coverage %.2fx; residual gap %.2f %s" % (top["liquidity_ratio"], system["unresolved_liquidity_gap"], result["scenario"]["currency"]),
            "%s has the weakest post-stress liquidity coverage after runoff, funding withdrawal, and modeled asset sales." % top["name"],
            "Validate collateral eligibility, settlement timing, committed lines, and operational draw steps before the runoff window.",
            "Reduce the facility amount if a rerun with documented committed sources keeps every liquidity ratio at or above 1.0.",
        ))
    if capital_rows:
        weakest = capital_rows[0]
        actions.append(_action(
            "SG-ACT-03", min(3, len(actions) + 1), "Set capital conservation trigger", "CRO / prudential supervision",
            "%s post-stress capital ratio %.2f%%" % (weakest["name"], weakest["capital_ratio"] * 100.0),
            "The ratio falls below the configured %.2f%% capital buffer." % (result["scenario"]["capital_threshold"] * 100.0),
            "Freeze discretionary distributions, obtain a credible capital source schedule, and rerun using verified loss absorption.",
            "Release restrictions only when the stressed ratio clears the buffer with a documented margin.",
        ))
    if system["fire_sale_loss"] > 0:
        actions.append(_action(
            "SG-ACT-04", min(4, len(actions) + 1), "Ring-fence correlated asset sales", "Market operations / treasury",
            "Modeled fire-sale loss %.2f %s" % (system["fire_sale_loss"], result["scenario"]["currency"]),
            "Liquidity shortfalls force securities sales and convert a funding shock into capital erosion.",
            "Sequence collateralized funding before outright sales; assign venue, size, and price-dislocation limits by institution.",
            "Cancel the sale guardrail if committed funding covers the modeled gap without increasing concentration risk.",
        ))
    if critical:
        leaders = ", ".join(item["id"] for item in critical[:3])
        actions.append(_action(
            "SG-ACT-05", min(5, len(actions) + 1), "Intensify monitoring on network pivots", "Financial-stability unit",
            "Highest composite systemic nodes: %s" % leaders,
            "The score combines asset share, bilateral lending, borrowing, and loss-transmission rank; it is not a default probability.",
            "Request daily liquidity, top-counterparty, collateral, and payment-flow updates from the ranked nodes.",
            "Rotate the watchlist when updated exposure files materially change the centrality order.",
        ))
    if not actions:
        actions.append(_action(
            "SG-ACT-00", 3, "Preserve the scenario as a monitoring baseline", "Financial-stability unit",
            "No defaults, capital breaches, or residual liquidity gaps",
            "The configured shock remains inside modeled buffers; this is not evidence that unmodeled channels are safe.",
            "Save the input fingerprint, confirm missing off-balance-sheet exposures, and rerun after material balance-sheet changes.",
            "Escalate if verified inputs reduce the reverse-stress threshold or introduce a capital/liquidity breach.",
        ))

    reverse_text = (
        "Target first binds at %.3fx severity via %s." % (reverse["threshold_severity"], ", ".join(reverse.get("triggered_by") or []))
        if reverse.get("found") else reverse.get("message", "Reverse target not reached.")
    )
    if reverse.get("non_monotonic"):
        reverse_text += " The sampled breach predicate is non-monotonic; inspect all reported intervals."
    decision = "ACTIVATE" if default_rows else "PRE-POSITION" if capital_rows or liquidity_rows else "MONITOR"
    record = {
        "record_id": "SG-DR-%s" % _datetime.datetime.utcnow().strftime("%Y%m%d-%H%M%S"),
        "created_at_utc": _datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "scenario": result["scenario"]["name"],
        "decision": decision,
        "decision_basis": [
            "%d defaults and %d non-default capital breaches" % (system["default_count"], system["capital_breach_count"]),
            "System equity loss %.2f%%; loss amplification %.2fx" % (system["equity_loss_pct"] * 100.0, system["loss_amplification"]),
            "Residual liquidity gap %.2f %s" % (system["unresolved_liquidity_gap"], result["scenario"]["currency"]),
            reverse_text,
        ],
        "assumption_snapshot": result["scenario"],
        "data_confidence": imported.get("quality", {}).get("confidence", "unknown"),
        "data_warnings": imported.get("quality", {}).get("warnings", []),
        "binding_institutions": reverse.get("binding_institutions", []),
        "action_ids": [item["id"] for item in actions],
        "limitations": [
            "Static balance sheets; no behavioral management response unless encoded as a scenario change.",
            "Bilateral CSV coverage determines the visible contagion network.",
            "Haircuts and runoff rates are scenario assumptions, not forecasts or probabilities.",
            "The AI layer may explain these fields but cannot change calculated results.",
        ] + (["Cascade propagation stopped at max_rounds; terminal defaults remain unprocessed."] if system.get("cascade_truncated") else []),
    }
    return {
        "system_action_plan": {"decision": decision, "actions": actions},
        "decision_record": record,
    }


def export_markdown(bundle: Dict[str, Any]) -> str:
    result = bundle["result"]
    plan = bundle["system_action_plan"]
    record = bundle["decision_record"]
    system = result["system"]
    lines = [
        "# StabilityGrid System Action Plan",
        "",
        "**Decision:** %s  " % plan["decision"],
        "**Scenario:** %s  " % record["scenario"],
        "**Record:** %s" % record["record_id"],
        "",
        "## System signal",
        "",
        "- Stability index: %.2f / 100" % system["stability_index"],
        "- Defaults: %d (%s)" % (system["default_count"], ", ".join(system["defaults"]) or "none"),
        "- Equity loss: %.2f%%" % (system["equity_loss_pct"] * 100.0),
        "- Loss amplification: %.2fx" % system["loss_amplification"],
        "- Unresolved liquidity gap: %.2f %s" % (system["unresolved_liquidity_gap"], result["scenario"]["currency"]),
        "",
        "## Prioritized actions",
        "",
    ]
    for item in plan["actions"]:
        lines.extend([
            "### P%d · %s · %s" % (item["priority"], item["id"], item["title"]),
            "",
            "- Owner: %s" % item["owner"],
            "- Trigger: %s" % item["trigger"],
            "- Why: %s" % item["rationale"],
            "- Next step: %s" % item["next_step"],
            "- Reverse when: %s" % item["reversal_condition"],
            "",
        ])
    lines.extend(["## Decision record", ""])
    for item in record["decision_basis"]:
        lines.append("- %s" % item)
    lines.extend(["", "## Limitations", ""])
    for item in record["limitations"]:
        lines.append("- %s" % item)
    lines.extend(["", "_Decision support only. Not a forecast, regulatory filing, or investment recommendation._", ""])
    return "\n".join(lines)
