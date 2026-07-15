"""Capital, liquidity, fire-sale, and iterative default-cascade engine."""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List

from .models import Exposure, Institution, InstitutionState, Scenario
from .network import compute_network_metrics


EPSILON = 1e-9


def _effective(value: float, severity: float, cap: float = 1.0) -> float:
    return max(0.0, min(cap, float(value) * max(0.0, severity)))


def _fire_sales(
    states: List[InstitutionState],
    scenario: Scenario,
    severity: float,
    cumulative_book_sold: float,
    total_system_securities: float,
) -> Dict[str, Any]:
    """Clear one simultaneous fire-sale batch at a shared pressure level.

    Sale pressure includes every institution in the current batch.  A monotone
    fixed-point iteration starts from zero current sales and therefore finds the
    least clearing solution.  Sorting by institution ID and using ``fsum`` make
    the result invariant to CSV row order.
    """

    ordered = sorted(states, key=lambda item: item.id)
    eligible = []
    for state in ordered:
        gap = max(0.0, -state.cash_liquidity)
        state.liquidity_gap = gap
        if gap > EPSILON and state.securities_remaining > EPSILON:
            eligible.append((state, gap))
    if not eligible:
        return {"sales": {}, "book_sold": 0.0, "iterations": 0, "converged": True, "pressure": cumulative_book_sold / max(EPSILON, total_system_securities)}

    estimate = 0.0
    converged = False
    iterations = 0
    tolerance = 1e-11
    for iterations in range(1, 201):
        pressure = (cumulative_book_sold + estimate) / max(EPSILON, total_system_securities)
        planned = []
        for state, gap in eligible:
            depth = max(0.05, getattr(state, "market_depth", 1.0))
            haircut = min(
                0.85,
                _effective(scenario.fire_sale_haircut, severity, 0.80)
                * (1.0 + scenario.market_impact * pressure / depth),
            )
            planned.append(min(state.securities_remaining, gap / max(EPSILON, 1.0 - haircut)))
        next_estimate = math.fsum(planned)
        if abs(next_estimate - estimate) <= tolerance * max(1.0, next_estimate):
            estimate = next_estimate
            converged = True
            break
        estimate = next_estimate

    pressure = (cumulative_book_sold + estimate) / max(EPSILON, total_system_securities)
    sales = {}
    for state, gap in eligible:
        depth = max(0.05, getattr(state, "market_depth", 1.0))
        haircut = min(
            0.85,
            _effective(scenario.fire_sale_haircut, severity, 0.80)
            * (1.0 + scenario.market_impact * pressure / depth),
        )
        book_sold = min(state.securities_remaining, gap / max(EPSILON, 1.0 - haircut))
        proceeds = book_sold * (1.0 - haircut)
        loss = book_sold - proceeds
        state.securities_remaining -= book_sold
        state.cash_liquidity += proceeds
        state.fire_sale_proceeds += proceeds
        state.fire_sale_loss += loss
        state.equity -= loss
        state.liquidity_gap = max(0.0, -state.cash_liquidity)
        sales[state.id] = {"book_sold": book_sold, "proceeds": proceeds, "loss": loss, "haircut": haircut}
    total_sold = math.fsum(item["book_sold"] for item in sales.values())
    return {
        "sales": sales,
        "book_sold": total_sold,
        "iterations": iterations,
        "converged": converged,
        "pressure": (cumulative_book_sold + total_sold) / max(EPSILON, total_system_securities),
    }


def _set_ratios(state: InstitutionState) -> None:
    state.capital_ratio = state.equity / max(EPSILON, state.rwa)
    outflows = state.deposit_outflow + state.wholesale_outflow + state.contagion_funding_outflow
    state.liquidity_ratio = max(0.0, state.cash_liquidity) / max(EPSILON, outflows)


def _default_reasons(state: InstitutionState, scenario: Scenario) -> List[str]:
    reasons = []
    if state.equity <= EPSILON or state.capital_ratio <= scenario.default_capital_ratio:
        reasons.append("solvency_exhausted")
    if state.liquidity_gap / max(EPSILON, state.total_assets) >= scenario.liquidity_default_gap_pct:
        reasons.append("unfunded_liquidity_gap")
    return reasons


def _event(round_number: int, kind: str, institution_id: str, amount: float, detail: str, source: str = "") -> Dict[str, Any]:
    return {
        "round": round_number,
        "kind": kind,
        "institution_id": institution_id,
        "source": source,
        "amount": round(float(amount), 6),
        "detail": detail,
    }


def simulate(
    institutions_raw: List[Dict[str, Any]],
    exposures_raw: List[Dict[str, Any]],
    scenario_raw: Dict[str, Any],
) -> Dict[str, Any]:
    institutions = sorted((Institution(**item) for item in institutions_raw), key=lambda item: item.id)
    exposures = sorted(
        (Exposure(**item) for item in exposures_raw),
        key=lambda item: (item.lender_id, item.borrower_id, item.instrument, item.amount, item.lgd),
    )
    scenario = Scenario(**scenario_raw)
    severity = max(0.0, scenario.severity)
    states = {}  # type: Dict[str, InstitutionState]
    total_securities = math.fsum(item.securities for item in institutions) or 1.0
    cumulative_book_sold = 0.0
    timeline = []  # type: List[Dict[str, Any]]
    fire_sale_batches = []  # type: List[Dict[str, Any]]

    for institution in institutions:
        kind_multiplier = float(scenario.type_shocks.get(institution.kind, 1.0))
        residual_assets = max(0.0, institution.total_assets - institution.cash - institution.liquid_assets - institution.securities - institution.loans)
        direct_loss = (
            institution.loans * _effective(scenario.loan_loss_rate * kind_multiplier, severity)
            + institution.securities * _effective(scenario.securities_haircut, severity)
            + residual_assets * _effective(scenario.other_asset_loss_rate * kind_multiplier, severity)
        )
        insured = institution.insured_deposit_share
        runoff_rate = _effective(
            scenario.deposit_runoff_rate * (insured + (1.0 - insured) * scenario.uninsured_runoff_multiplier)
            + scenario.rate_shock_pct * institution.deposit_beta * (1.0 - insured),
            severity,
        )
        deposit_outflow = institution.deposits * runoff_rate
        wholesale_outflow = institution.short_term_funding * _effective(scenario.wholesale_funding_withdrawal, severity)
        state = InstitutionState(
            id=institution.id,
            name=institution.name,
            kind=institution.kind,
            total_assets=institution.total_assets,
            rwa=institution.rwa,
            opening_equity=institution.equity,
            equity=institution.equity - direct_loss,
            cash_liquidity=institution.cash + institution.liquid_assets - deposit_outflow - wholesale_outflow,
            securities_remaining=institution.securities,
            direct_asset_loss=direct_loss,
            deposit_outflow=deposit_outflow,
            wholesale_outflow=wholesale_outflow,
        )
        # Store a non-schema helper used only during fire-sale calculations.
        setattr(state, "market_depth", institution.market_depth)
        states[state.id] = state
        timeline.append(_event(0, "direct_asset_loss", state.id, direct_loss, "Loan, security, and residual-asset shock"))
        timeline.append(_event(0, "deposit_runoff", state.id, deposit_outflow, "Insured/uninsured deposit runoff"))
        if wholesale_outflow > EPSILON:
            timeline.append(_event(0, "wholesale_withdrawal", state.id, wholesale_outflow, "Short-term wholesale funding withdrawal"))

    batch = _fire_sales(list(states.values()), scenario, severity, cumulative_book_sold, total_securities)
    cumulative_book_sold += batch["book_sold"]
    fire_sale_batches.append({
        "round": 0, "book_sold": round(batch["book_sold"], 6),
        "pressure": round(batch["pressure"], 8), "iterations": batch["iterations"],
        "converged": batch["converged"],
    })
    for state_id in sorted(batch["sales"]):
        sale = batch["sales"][state_id]
        timeline.append(_event(0, "fire_sale", state_id, sale["loss"], "Sold %.2f at %.1f%% simultaneous-clearing haircut" % (sale["book_sold"], sale["haircut"] * 100.0)))
    for state in states.values():
        _set_ratios(state)

    newly_defaulted = []
    for state in states.values():
        reasons = _default_reasons(state, scenario)
        if reasons:
            state.defaulted = True
            state.default_round = 0
            state.breach_reasons.extend(reasons)
            newly_defaulted.append(state.id)
            timeline.append(_event(0, "default", state.id, max(0.0, -state.equity), "+".join(reasons)))
        elif state.capital_ratio < scenario.capital_threshold:
            state.breach_reasons.append("capital_buffer_breach")
        if state.liquidity_gap > EPSILON and "unfunded_liquidity_gap" not in state.breach_reasons:
            state.breach_reasons.append("liquidity_watch")

    cascade_rounds = [{
        "round": 0,
        "label": "DIRECT SHOCK",
        "new_defaults": sorted(newly_defaulted),
        "events": [item for item in timeline if item["round"] == 0],
    }]
    processed_defaults = set()
    round_number = 0
    while newly_defaulted and round_number < scenario.max_rounds:
        round_number += 1
        active_defaults = sorted(item for item in newly_defaulted if item not in processed_defaults)
        if not active_defaults:
            break
        processed_defaults.update(active_defaults)
        credit_parts = {item.id: [] for item in institutions}
        funding_parts = {item.id: [] for item in institutions}
        credit_sources = {item.id: set() for item in institutions}
        funding_sources = {item.id: set() for item in institutions}
        for exposure in exposures:
            if exposure.borrower_id in active_defaults and not states[exposure.lender_id].defaulted:
                recovery_credit = 1.0 - 0.65 * exposure.secured_share
                loss = min(
                    exposure.amount,
                    exposure.amount * exposure.lgd * scenario.counterparty_lgd_multiplier * recovery_credit,
                )
                credit_parts[exposure.lender_id].append(loss)
                credit_sources[exposure.lender_id].add(exposure.borrower_id)
            if exposure.lender_id in active_defaults and not states[exposure.borrower_id].defaulted:
                withdrawal_rate = min(1.0, exposure.funding_dependency * (0.35 + _effective(scenario.wholesale_funding_withdrawal, severity)))
                outflow = exposure.amount * withdrawal_rate
                funding_parts[exposure.borrower_id].append(outflow)
                funding_sources[exposure.borrower_id].add(exposure.lender_id)

        round_events = []
        for institution_id, state in states.items():
            if state.defaulted:
                continue
            loss = math.fsum(credit_parts[institution_id])
            outflow = math.fsum(funding_parts[institution_id])
            if loss > EPSILON:
                state.counterparty_loss += loss
                state.equity -= loss
                round_events.append(_event(round_number, "counterparty_loss", institution_id, loss, "Defaulted-borrower claim loss", ",".join(sorted(credit_sources[institution_id]))))
            if outflow > EPSILON:
                state.contagion_funding_outflow += outflow
                state.cash_liquidity -= outflow
                round_events.append(_event(round_number, "funding_contagion", institution_id, outflow, "Funding withdrawn by failed lender", ",".join(sorted(funding_sources[institution_id]))))

        survivors = [state for state in states.values() if not state.defaulted]
        batch = _fire_sales(survivors, scenario, severity, cumulative_book_sold, total_securities)
        cumulative_book_sold += batch["book_sold"]
        fire_sale_batches.append({
            "round": round_number, "book_sold": round(batch["book_sold"], 6),
            "pressure": round(batch["pressure"], 8), "iterations": batch["iterations"],
            "converged": batch["converged"],
        })
        for institution_id in sorted(batch["sales"]):
            sale = batch["sales"][institution_id]
            round_events.append(_event(round_number, "fire_sale", institution_id, sale["loss"], "Sold %.2f at %.1f%% simultaneous-clearing haircut" % (sale["book_sold"], sale["haircut"] * 100.0)))
        for state in survivors:
            _set_ratios(state)

        next_defaults = []
        for state in states.values():
            if state.defaulted:
                continue
            reasons = _default_reasons(state, scenario)
            if reasons:
                state.defaulted = True
                state.default_round = round_number
                state.breach_reasons.extend(item for item in reasons if item not in state.breach_reasons)
                next_defaults.append(state.id)
                all_sources = sorted(credit_sources[state.id] | funding_sources[state.id])
                round_events.append(_event(round_number, "default", state.id, max(0.0, -state.equity), "+".join(reasons), ",".join(all_sources)))
            elif state.capital_ratio < scenario.capital_threshold and "capital_buffer_breach" not in state.breach_reasons:
                state.breach_reasons.append("capital_buffer_breach")
            if state.liquidity_gap > EPSILON and "liquidity_watch" not in state.breach_reasons:
                state.breach_reasons.append("liquidity_watch")
        cascade_rounds.append({
            "round": round_number,
            "label": "CASCADE %02d" % round_number,
            "source_defaults": sorted(active_defaults),
            "new_defaults": sorted(next_defaults),
            "events": round_events,
        })
        timeline.extend(round_events)
        newly_defaulted = sorted(next_defaults)

    cascade_truncated = bool(newly_defaulted)
    cascade_converged = not cascade_truncated
    unprocessed_defaults = sorted(newly_defaulted) if cascade_truncated else []

    state_rows = []
    for state in states.values():
        _set_ratios(state)
        row = state.as_dict()
        row["loss_total"] = round(state.direct_asset_loss + state.counterparty_loss + state.fire_sale_loss, 6)
        row["status"] = (
            "default" if state.defaulted else
            "capital_breach" if state.capital_ratio < scenario.capital_threshold else
            "liquidity_watch" if state.liquidity_gap > EPSILON or state.liquidity_ratio < 1.0 else
            "resilient"
        )
        state_rows.append(row)
    state_rows.sort(key=lambda item: (not item["defaulted"], item["capital_ratio"], item["id"]))
    opening_equity = math.fsum(item.opening_equity for item in states.values())
    closing_equity = math.fsum(item.equity for item in states.values())
    direct_loss = math.fsum(item.direct_asset_loss for item in states.values())
    counterparty_loss = math.fsum(item.counterparty_loss for item in states.values())
    fire_sale_loss = math.fsum(item.fire_sale_loss for item in states.values())
    total_loss = math.fsum((direct_loss, counterparty_loss, fire_sale_loss))
    defaults = sorted(
        [item.id for item in states.values() if item.defaulted],
        key=lambda item: (states[item].default_round, item),
    )
    capital_breaches = sorted([item.id for item in states.values() if item.capital_ratio < scenario.capital_threshold and not item.defaulted])
    total_outflows = math.fsum(item.deposit_outflow + item.wholesale_outflow + item.contagion_funding_outflow for item in states.values())
    total_gap = math.fsum(item.liquidity_gap for item in states.values())
    loss_pct = total_loss / max(EPSILON, opening_equity)
    stability_index = max(0.0, 100.0 - min(100.0, 58.0 * loss_pct + 32.0 * len(defaults) / max(1, len(states)) + 10.0 * min(1.0, total_gap / max(EPSILON, total_outflows))))
    network = compute_network_metrics(institutions_raw, exposures_raw, state_rows)
    return {
        "scenario": scenario.as_dict(),
        "system": {
            "opening_equity": round(opening_equity, 6),
            "closing_equity": round(closing_equity, 6),
            "direct_asset_loss": round(direct_loss, 6),
            "counterparty_loss": round(counterparty_loss, 6),
            "fire_sale_loss": round(fire_sale_loss, 6),
            "total_loss": round(total_loss, 6),
            "equity_loss_pct": round(loss_pct, 8),
            "loss_amplification": round(total_loss / max(EPSILON, direct_loss), 6),
            "deposit_outflow": round(math.fsum(item.deposit_outflow for item in states.values()), 6),
            "funding_outflow": round(math.fsum(item.wholesale_outflow + item.contagion_funding_outflow for item in states.values()), 6),
            "unresolved_liquidity_gap": round(total_gap, 6),
            "defaults": defaults,
            "default_count": len(defaults),
            "capital_breaches": capital_breaches,
            "capital_breach_count": len(capital_breaches),
            "cascade_rounds": max([item["round"] for item in cascade_rounds] or [0]),
            "cascade_converged": cascade_converged,
            "cascade_truncated": cascade_truncated,
            "unprocessed_defaults": unprocessed_defaults,
            "fire_sale_solver_converged": all(item["converged"] for item in fire_sale_batches),
            "stability_index": round(stability_index, 2),
        },
        "institutions": state_rows,
        "cascade": {
            "rounds": cascade_rounds,
            "timeline": timeline,
            "converged": cascade_converged,
            "truncated": cascade_truncated,
            "unprocessed_defaults": unprocessed_defaults,
            "fire_sale_batches": fire_sale_batches,
        },
        "network": network,
    }


def run_analysis(imported: Dict[str, Any], scenario_overrides: Dict[str, Any] = None) -> Dict[str, Any]:
    scenario = copy.deepcopy(imported.get("scenario") or {})
    overrides = scenario_overrides or {}
    unknown = sorted(set(overrides) - set(scenario))
    if unknown:
        raise ValueError("scenario overrides have unknown fields: %s" % ", ".join(unknown))
    scenario.update(overrides)
    # Overrides are untrusted API input too.  Re-run the same canonical parser
    # used for scenario.json instead of bypassing bounds and finite checks.
    from .ingest import parse_scenario
    scenario = parse_scenario(scenario).as_dict()
    result = simulate(imported["institutions"], imported["exposures"], scenario)
    from .reverse import reverse_stress
    reverse = reverse_stress(imported["institutions"], imported["exposures"], scenario)
    from .actions import build_outputs
    outputs = build_outputs(imported, result, reverse)
    return {
        "schema_version": 1,
        "imported": imported,
        "result": result,
        "reverse_stress": reverse,
        "system_action_plan": outputs["system_action_plan"],
        "decision_record": outputs["decision_record"],
    }
