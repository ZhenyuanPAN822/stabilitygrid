# StabilityGrid methodology

StabilityGrid is a deterministic, comparative-statics stress engine. It is designed to make assumptions, transmission paths, and action triggers inspectable. It does not estimate event probabilities.

## 1. Canonical state

Each institution supplies total assets, asset buckets, deposit and non-deposit funding, equity, and risk-weighted assets. The engine keeps separate cumulative ledgers for direct asset loss, counterparty loss, fire-sale loss, deposit outflow, wholesale outflow, contagion funding outflow, fire-sale proceeds, residual liquidity gap, and default round.

Each directed edge supplies a lender, borrower, claim amount, loss-given-default, secured share, and funding-dependency share. The same edge can therefore transmit both borrower credit loss and failed-lender funding withdrawal.

## 2. Direct asset loss

For institution `i`:

```text
direct_loss_i = loans_i × loan_loss_rate × type_shock_i × severity
              + securities_i × securities_haircut × severity
              + residual_assets_i × other_asset_loss_rate × type_shock_i × severity
```

Rates are capped at 100%. Residual assets are the positive difference between total assets and the four identified asset buckets.

## 3. Deposit and wholesale funding shock

The institution-specific deposit runoff rate is:

```text
severity × [
  base_runoff × (insured_share + uninsured_share × uninsured_multiplier)
  + rate_shock × deposit_beta × uninsured_share
]
```

The result is capped at 100% of deposits. Short-term wholesale funding is reduced by the scenario withdrawal rate times severity, also capped at 100%.

Initial liquidity is `cash + liquid_assets - deposit_outflow - wholesale_outflow`.

## 4. Fire sale

When liquidity is negative, securities are sold to cover the gap. Institutions that need to sell in the same cascade round are cleared as one simultaneous batch. Effective haircut increases with the combined pressure from earlier batches and the current batch:

```text
effective_haircut = base_haircut × severity
                    × (1 + market_impact × cumulative_book_sold / system_securities / institution_market_depth)
```

For a simultaneous batch, `cumulative_book_sold` includes both prior batches and the current batch's candidate sales. The haircut is capped at 85%. Book value sold is `gap / (1 - haircut)`, capped by remaining securities. The engine solves the batch to a least fixed point before applying any institution's sale. Sale proceeds increase liquidity; discount loss reduces equity. Stable institution ordering and stable summation make the clearing result invariant to CSV row order. The result reports whether every fire-sale batch solver converged.

## 5. Default and buffer states

- `default`: equity is exhausted, capital ratio crosses `default_capital_ratio`, or residual liquidity gap / total assets reaches `liquidity_default_gap_pct`;
- `capital_breach`: not defaulted, but equity/RWA is below `capital_threshold`;
- `liquidity_watch`: not defaulted, but residual gap remains or post-stress liquidity coverage is below 1;
- `resilient`: none of the above.

These labels are scenario states, not legal or regulatory determinations.

## 6. Iterative cascade

For every new borrower default, a surviving lender recognizes:

```text
min(exposure,
    exposure × LGD × counterparty_lgd_multiplier
    × (1 - 0.65 × secured_share))
```

For every new lender default, a surviving borrower loses:

```text
exposure × funding_dependency × (0.35 + stressed wholesale withdrawal rate)
```

The withdrawal factor is capped at 100%. Losses and outflows from every default in one round are aggregated before new defaults are evaluated. New liquidity gaps can trigger another endogenous fire sale. The loop stops when no new defaults appear or the configured round limit is reached. The result distinguishes `cascade_converged` from `cascade_truncated` and reports `unprocessed_defaults`; a truncated cascade is an unresolved model boundary, not a completed equilibrium.

## 7. Network metrics

The directed exposure graph reports density, lending-concentration HHI, strong connected components, and institution lending/borrowing volumes. Density uses unique directed lender-borrower pairs divided by `n * (n - 1)`, so duplicate exposure rows do not inflate coverage. The loss-transmission rank follows the borrower-to-lender direction because borrower default harms its lenders. A composite systemic score combines:

- 30% system asset share;
- 25% bilateral lending share;
- 25% bilateral borrowing share;
- 20% normalized loss-transmission rank.

The score prioritizes inspection. It is not a probability, rating, or regulatory designation.

The system `stability_index` is a bounded comparative score:

```text
100 - min(100,
          58 * system_equity_loss_ratio
          + 32 * default_share
          + 10 * min(1, unresolved_liquidity_gap / total_outflows))
```

It is an estimated heuristic for comparing runs under the same methodology. It is not a regulatory capital, liquidity, probability, or supervisory metric.

`data_confidence` describes structural coverage only. It is `high` when there are at least five institutions, unique directed-pair coverage is at least 25%, and ingestion produced no warnings; otherwise it is `medium` or `low` according to the same coverage signals. It does not validate source accuracy, completeness, freshness, or economic representativeness.

## 8. Reverse stress

The reverse target is reached when either configured condition binds:

- defaults are at least `reverse_target_defaults`; or
- system equity loss ratio is at least `reverse_target_equity_loss_pct`.

The engine first evaluates a 256-step severity grid from zero through `reverse_max_severity`. It locates the earliest sampled safe-to-breach interval and then performs 24 bisection passes inside that local bracket. This finds interior breaches even when the upper endpoint later becomes safe because of capped or non-monotonic model effects. The result reports the grid resolution, all sampled breach intervals, whether the sampled response is non-monotonic, the last-safe / first-breach bracket, binding institutions, trigger type, and numerical precision. A breach narrower than the grid resolution can still be missed; `found: false` means no breach was observed on this bounded search, not that no mathematical breach exists.

## 9. Action logic

Actions are rule-based outputs from the deterministic result. Each action includes an ID, priority, owner, trigger, evidence-grounded rationale, next executable step, and reversal condition. AI is not involved in their creation.

## Known model boundaries

The model does not natively include probability distributions, time-varying balance sheets, endogenous policy response, collateral eligibility, legal netting sets, derivatives replacement cost, payment queues, or multi-currency conversion. Such effects should be represented through inputs or treated as explicit qualitative limitations.
