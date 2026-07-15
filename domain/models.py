"""Canonical input models for institutions, bilateral exposures, and scenarios.

The web layer deliberately deals in plain dictionaries.  Dataclasses give the
analytical core an explicit contract without introducing third-party runtime
dependencies.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class Institution:
    id: str
    name: str
    kind: str
    total_assets: float
    cash: float
    liquid_assets: float
    securities: float
    loans: float
    deposits: float
    short_term_funding: float
    long_term_debt: float
    equity: float
    rwa: float
    insured_deposit_share: float = 0.55
    deposit_beta: float = 0.45
    market_depth: float = 1.0
    notes: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Exposure:
    lender_id: str
    borrower_id: str
    amount: float
    lgd: float = 0.55
    secured_share: float = 0.0
    funding_dependency: float = 0.0
    instrument: str = "unsecured"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Scenario:
    name: str = "Supervisory compound shock"
    description: str = "Asset loss, deposit flight, wholesale withdrawal, and bilateral contagion."
    currency: str = "USD mn"
    loan_loss_rate: float = 0.035
    securities_haircut: float = 0.08
    other_asset_loss_rate: float = 0.01
    deposit_runoff_rate: float = 0.10
    uninsured_runoff_multiplier: float = 2.2
    rate_shock_pct: float = 0.02
    wholesale_funding_withdrawal: float = 0.24
    counterparty_lgd_multiplier: float = 1.0
    fire_sale_haircut: float = 0.16
    market_impact: float = 0.18
    capital_threshold: float = 0.045
    default_capital_ratio: float = 0.0
    liquidity_default_gap_pct: float = 0.025
    max_rounds: int = 12
    severity: float = 1.0
    reverse_target_defaults: int = 1
    reverse_target_equity_loss_pct: float = 0.22
    reverse_max_severity: float = 5.0
    type_shocks: Dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class InstitutionState:
    id: str
    name: str
    kind: str
    total_assets: float
    rwa: float
    opening_equity: float
    equity: float
    cash_liquidity: float
    securities_remaining: float
    direct_asset_loss: float = 0.0
    counterparty_loss: float = 0.0
    fire_sale_loss: float = 0.0
    deposit_outflow: float = 0.0
    wholesale_outflow: float = 0.0
    contagion_funding_outflow: float = 0.0
    fire_sale_proceeds: float = 0.0
    liquidity_gap: float = 0.0
    capital_ratio: float = 0.0
    liquidity_ratio: float = 0.0
    defaulted: bool = False
    default_round: int = -1
    breach_reasons: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)
