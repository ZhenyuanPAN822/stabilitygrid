"""CSV/JSON ingestion, validation, and canonicalization."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import fields
from typing import Any, Dict, Iterable, List, Tuple

from .models import Exposure, Institution, Scenario


INSTITUTION_REQUIRED = {
    "id", "name", "type", "total_assets", "cash", "liquid_assets", "securities",
    "loans", "deposits", "short_term_funding", "long_term_debt", "equity", "rwa",
}
EXPOSURE_REQUIRED = {"lender_id", "borrower_id", "amount"}


def _bounded(value: Any, label: str, low: float = 0.0, high: float = 1.0) -> float:
    number = _number(value, label)
    if number < low or number > high:
        raise ValueError("%s must be between %s and %s" % (label, low, high))
    return number


def _number(value: Any, label: str, minimum: float = 0.0) -> float:
    raw = str(value if value is not None else "").strip().replace(",", "")
    if raw == "":
        raise ValueError("%s is required" % label)
    try:
        number = float(raw)
    except ValueError as exc:
        raise ValueError("%s must be numeric" % label) from exc
    if number < minimum:
        raise ValueError("%s must be at least %s" % (label, minimum))
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("%s must be finite" % label)
    return number


def _rows(text: str, required: Iterable[str], label: str) -> Tuple[List[Dict[str, str]], List[str]]:
    if not str(text or "").strip():
        raise ValueError("%s CSV is empty" % label)
    stream = io.StringIO(str(text).lstrip("\ufeff"))
    reader = csv.DictReader(stream)
    headers = {str(item or "").strip() for item in (reader.fieldnames or [])}
    missing = sorted(set(required) - headers)
    if missing:
        raise ValueError("%s CSV is missing columns: %s" % (label, ", ".join(missing)))
    rows = []
    for index, row in enumerate(reader, 2):
        if not any(str(value or "").strip() for value in row.values()):
            continue
        rows.append({str(key).strip(): str(value or "").strip() for key, value in row.items() if key is not None})
    if not rows:
        raise ValueError("%s CSV has no data rows" % label)
    return rows, sorted(headers)


def parse_institutions(text: str) -> Tuple[List[Institution], List[str]]:
    rows, headers = _rows(text, INSTITUTION_REQUIRED, "institutions")
    institutions = []
    seen = set()
    warnings = []
    for index, row in enumerate(rows, 2):
        prefix = "institutions row %s" % index
        institution_id = row["id"].strip()
        if not institution_id:
            raise ValueError("%s id is required" % prefix)
        if institution_id in seen:
            raise ValueError("duplicate institution id: %s" % institution_id)
        seen.add(institution_id)
        inst = Institution(
            id=institution_id,
            name=row["name"].strip() or institution_id,
            kind=row["type"].strip() or "bank",
            total_assets=_number(row["total_assets"], prefix + " total_assets", 0.01),
            cash=_number(row["cash"], prefix + " cash"),
            liquid_assets=_number(row["liquid_assets"], prefix + " liquid_assets"),
            securities=_number(row["securities"], prefix + " securities"),
            loans=_number(row["loans"], prefix + " loans"),
            deposits=_number(row["deposits"], prefix + " deposits"),
            short_term_funding=_number(row["short_term_funding"], prefix + " short_term_funding"),
            long_term_debt=_number(row["long_term_debt"], prefix + " long_term_debt"),
            equity=_number(row["equity"], prefix + " equity", 0.000001),
            rwa=_number(row["rwa"], prefix + " rwa", 0.000001),
            insured_deposit_share=_bounded(row.get("insured_deposit_share", "0.55"), prefix + " insured_deposit_share"),
            deposit_beta=_bounded(row.get("deposit_beta", "0.45"), prefix + " deposit_beta"),
            market_depth=_number(row.get("market_depth", "1"), prefix + " market_depth", 0.05),
            notes=row.get("notes", ""),
        )
        identified_assets = inst.cash + inst.liquid_assets + inst.securities + inst.loans
        if identified_assets > inst.total_assets * 1.08:
            warnings.append("%s identified asset buckets exceed total assets by more than 8%%" % inst.id)
        if inst.equity >= inst.total_assets:
            warnings.append("%s equity is not below total assets" % inst.id)
        institutions.append(inst)
    if len(institutions) < 2:
        warnings.append("A one-node system cannot produce network contagion.")
    return institutions, warnings


def parse_exposures(text: str, institution_ids: Iterable[str]) -> Tuple[List[Exposure], List[str]]:
    rows, headers = _rows(text, EXPOSURE_REQUIRED, "exposures")
    valid_ids = set(institution_ids)
    exposures = []
    warnings = []
    pairs = set()
    for index, row in enumerate(rows, 2):
        prefix = "exposures row %s" % index
        lender = row["lender_id"].strip()
        borrower = row["borrower_id"].strip()
        if lender not in valid_ids or borrower not in valid_ids:
            raise ValueError("%s references an unknown institution" % prefix)
        if lender == borrower:
            raise ValueError("%s cannot be a self exposure" % prefix)
        key = (lender, borrower, row.get("instrument", "unsecured"))
        if key in pairs:
            warnings.append("duplicate %s -> %s instrument rows are treated as separate claims" % (lender, borrower))
        pairs.add(key)
        exposures.append(Exposure(
            lender_id=lender,
            borrower_id=borrower,
            amount=_number(row["amount"], prefix + " amount", 0.000001),
            lgd=_bounded(row.get("lgd", "0.55"), prefix + " lgd"),
            secured_share=_bounded(row.get("secured_share", "0"), prefix + " secured_share"),
            funding_dependency=_bounded(row.get("funding_dependency", "0"), prefix + " funding_dependency"),
            instrument=row.get("instrument", "unsecured") or "unsecured",
        ))
    return exposures, warnings


def parse_scenario(text_or_dict: Any) -> Scenario:
    if isinstance(text_or_dict, dict):
        payload = dict(text_or_dict)
    else:
        try:
            payload = json.loads(str(text_or_dict or "{}"))
        except json.JSONDecodeError as exc:
            raise ValueError("scenario JSON is invalid: %s" % exc.msg) from exc
    if not isinstance(payload, dict):
        raise ValueError("scenario JSON must be an object")
    allowed = {item.name for item in fields(Scenario)}
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError("scenario has unknown fields: %s" % ", ".join(unknown))
    base = Scenario().as_dict()
    base.update(payload)
    numeric_rates = (
        "loan_loss_rate", "securities_haircut", "other_asset_loss_rate", "deposit_runoff_rate",
        "rate_shock_pct", "wholesale_funding_withdrawal", "fire_sale_haircut", "market_impact",
        "capital_threshold", "liquidity_default_gap_pct", "reverse_target_equity_loss_pct",
    )
    for key in numeric_rates:
        base[key] = _bounded(base[key], key, 0.0, 1.0)
    base["default_capital_ratio"] = _bounded(base["default_capital_ratio"], "default_capital_ratio", -1.0, 1.0)
    base["uninsured_runoff_multiplier"] = _number(base["uninsured_runoff_multiplier"], "uninsured_runoff_multiplier", 0.0)
    base["counterparty_lgd_multiplier"] = _number(base["counterparty_lgd_multiplier"], "counterparty_lgd_multiplier", 0.0)
    base["severity"] = _number(base["severity"], "severity", 0.0)
    base["reverse_max_severity"] = _number(base["reverse_max_severity"], "reverse_max_severity", 0.01)
    base["max_rounds"] = max(1, min(int(base["max_rounds"]), 50))
    base["reverse_target_defaults"] = max(0, int(base["reverse_target_defaults"]))
    shocks = base.get("type_shocks") or {}
    if not isinstance(shocks, dict):
        raise ValueError("type_shocks must be an object")
    base["type_shocks"] = {str(key): _number(value, "type_shocks.%s" % key, 0.0) for key, value in shocks.items()}
    return Scenario(**base)


def parse_bundle(institutions_csv: str, exposures_csv: str, scenario_json: Any) -> Dict[str, Any]:
    institutions, institution_warnings = parse_institutions(institutions_csv)
    exposures, exposure_warnings = parse_exposures(exposures_csv, [item.id for item in institutions])
    scenario = parse_scenario(scenario_json)
    total_exposure = sum(item.amount for item in exposures)
    assets = sum(item.total_assets for item in institutions)
    unique_pairs = {(item.lender_id, item.borrower_id) for item in exposures}
    coverage = len(unique_pairs) / float(max(1, len(institutions) * (len(institutions) - 1)))
    warnings = institution_warnings + exposure_warnings
    confidence = "low"
    if len(institutions) >= 2 and exposures:
        confidence = "medium"
    if len(institutions) >= 5 and coverage >= 0.25 and not warnings:
        confidence = "high"
    return {
        "schema_version": 1,
        "institutions": [item.as_dict() for item in institutions],
        "exposures": [item.as_dict() for item in exposures],
        "scenario": scenario.as_dict(),
        "quality": {
            "confidence": confidence,
            "warnings": warnings,
            "institution_count": len(institutions),
            "exposure_count": len(exposures),
            "network_coverage": round(coverage, 6),
            "exposure_to_assets": round(total_exposure / assets, 6) if assets else 0.0,
            "confidence_basis": "structural coverage only; not source accuracy or completeness",
        },
    }
