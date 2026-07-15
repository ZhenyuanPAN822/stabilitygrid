<!-- Hero Section -->
<div align="center">
  <h1>StabilityGrid</h1>
  <p><strong>AI Financial-System Stress &amp; Contagion Lab</strong><br>Trace solvency, liquidity, bilateral defaults, funding withdrawal, and fire-sale amplification.</p>
  <p>
    <img alt="Python 3.8+" src="https://img.shields.io/badge/Python-3.8%2B-07130f?style=flat-square">
    <img alt="tests 30" src="https://img.shields.io/badge/tests-30%20passing-e7b72f?style=flat-square">
    <img alt="stdlib only" src="https://img.shields.io/badge/runtime-stdlib%20only-43d69c?style=flat-square">
    <img alt="BYOK" src="https://img.shields.io/badge/AI-BYOK%20%2B%20offline%20mock-ff644b?style=flat-square">
    <img alt="MIT" src="https://img.shields.io/badge/license-MIT-e7b72f?style=flat-square">
  </p>
  <p><a href="README.zh-CN.md">简体中文</a> · <a href="docs/METHODOLOGY.md">Methodology</a> · <a href="docs/API.md">API</a> · <a href="docs/SECURITY.md">Security</a></p>
</div>

## Problem

Institution-level ratios do not reveal how stress crosses a financial network. A loss can become a deposit run, forced sale, counterparty default, and funding withdrawal before a static spreadsheet shows the system path.

## Why Existing Approaches Are Not Enough

Single-bank calculators miss bilateral and price-mediated feedback; opaque system scores hide why a node failed; unbounded AI chat can narrate systemic risk without reconciling balance sheets or exposures. StabilityGrid makes the cascade explicit and keeps AI outside the calculation loop.

## What This Project Does

StabilityGrid turns institution balance sheets, bilateral exposures, and an explicit scenario into a reproducible system-risk map. Deterministic local modules calculate direct losses, liquidity pressure, fire sales, iterative contagion, network diagnostics, reverse-stress thresholds, and an action plan. Optional BYOK AI may explain the saved result but cannot alter it.

## Why this is useful

The same source files produce a command map, cascade timeline, capital × liquidity matrix, node ledger, reverse threshold, and decision record—so an operator can inspect both the break point and the path that caused it.

## Key Features

- Marks loans, securities, and residual assets under a configurable compound shock.
- Models insured/uninsured deposit runoff, rate sensitivity, and short-term wholesale withdrawal.
- Clears marketable-security fire sales simultaneously with a fixed-point price calculation, so results are invariant to institution-row order.
- Iterates bilateral counterparty defaults and failed-lender funding withdrawal until the cascade stops or reaches the configured round limit.
- Computes directed-network density, concentration, strongly connected components, lending/borrowing centrality, and a PageRank-like loss-transmission score.
- Scans 256 severity points, records non-monotonic regions, and applies a local 24-pass bisection to the earliest target crossing.
- Shows a command-map network, cascade timeline, capital × liquidity matrix, node ledger, and live what-if controls.
- Exports a deterministic system action plan, decision record, or full analysis JSON.
- Supports local run history and resume, explicit progress/cancel/error states, provider validation, and provider-reported token usage.
- Reports cascade `converged` / `truncated` status and unprocessed defaults rather than presenting a round-capped cascade as complete.

| Responsibility | Deterministic local engine | Optional AI explanation |
|---|:---:|:---:|
| Reconcile balances and exposures | Yes | No |
| Calculate solvency, liquidity, fire sale, and contagion | Yes | No |
| Find the reverse-stress threshold and action plan | Yes | No |
| Explain the saved structured result | No | Yes |
| Alter calculated system state | No | No |

## Demo / Screenshots

![StabilityGrid completed regional CRE stress showing system posture, defaults, loss, reverse threshold, directed contagion map, and capital-liquidity matrix](docs/assets/stabilitygrid-overview.png)

![StabilityGrid workflow from field intake through system map and action orders](docs/assets/stabilitygrid-demo.gif)

## Contents

- [Problem](#problem)
- [What This Project Does](#what-this-project-does)
- [Key Features](#key-features)
- [Demo / Screenshots](#demo--screenshots)
- [Quick Start](#quick-start)
- [Example Input / Output](#example-input--output)
- [Use Cases](#use-cases)
- [How It Works](#how-it-works)
- [Project Structure](#project-structure)
- [Roadmap](#roadmap)
- [Limitations](#limitations)

## Quick Start

```powershell
git clone https://github.com/ZhenyuanPAN822/stabilitygrid.git
cd stabilitygrid
python server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000), choose a field exercise, and select **Run full system stress**.

Use another bind address or port when needed:

```powershell
python server.py --host 127.0.0.1 --port 8765
```

Run the complete regression suite:

```powershell
python -m unittest discover -s tests -v
python scripts\smoke.py
```

## Example Input / Output

The three-file contract below is accepted directly by the browser. A completed run returns system KPIs, per-node post-stress balance-sheet metrics, cascade rounds, edge losses and funding withdrawals, reverse-stress brackets, ranked actions, and JSON / Markdown exports.

### `institutions.csv`

Required columns:

`id,name,type,total_assets,cash,liquid_assets,securities,loans,deposits,short_term_funding,long_term_debt,equity,rwa`

Optional columns:

`insured_deposit_share,deposit_beta,market_depth,notes`

All amounts must use one consistent unit. The included fixtures use `USD mn`; StabilityGrid does not perform currency conversion.

### `exposures.csv`

Required columns:

`lender_id,borrower_id,amount`

Optional columns:

`lgd,secured_share,funding_dependency,instrument`

`lender_id → borrower_id` records the claim/funding direction. When the borrower defaults, loss transmits back to the lender. When a lender defaults, the modeled funding-dependent share can be withdrawn from its borrowers.

### `scenario.json`

The complete schema is visible in any fixture. Important fields include:

- asset shocks: `loan_loss_rate`, `securities_haircut`, `other_asset_loss_rate`, and `type_shocks`;
- funding shocks: `deposit_runoff_rate`, `uninsured_runoff_multiplier`, `rate_shock_pct`, and `wholesale_funding_withdrawal`;
- contagion: `counterparty_lgd_multiplier`, `fire_sale_haircut`, `market_impact`, and `max_rounds`;
- thresholds: `capital_threshold`, `default_capital_ratio`, and `liquidity_default_gap_pct`;
- reverse stress: `reverse_target_defaults`, `reverse_target_equity_loss_pct`, and `reverse_max_severity`.

Unknown scenario keys, missing node IDs, self-exposures, duplicate institution IDs, non-finite values, and out-of-range rate fields are rejected with explicit errors.

## How It Works

```mermaid
flowchart LR
    A[Institution balance sheets] --> D[Validated system state]
    B[Bilateral exposure network] --> D
    C[Explicit stress scenario] --> D
    D --> E[Direct solvency and liquidity losses]
    E --> F[Fire-sale price feedback]
    F --> G[Counterparty default and funding withdrawal]
    G -->|new breaches| F
    G --> H[Network diagnostics and cascade timeline]
    D --> I[Reverse-stress search]
    H --> J[System action plan]
    I --> J
    J --> K[Optional evidence-bounded BYOK AI explanation]
```

For institution *i*, the direct loss is:

```text
loans_i × loan_loss_rate × type_multiplier × severity
+ securities_i × securities_haircut × severity
+ residual_assets_i × other_asset_loss_rate × type_multiplier × severity
```

Deposit runoff combines the insured share, a multiplier on uninsured balances, and the institution's deposit beta. Short-term funding is withdrawn separately. Cash plus liquid assets absorb the outflow first.

If cash becomes negative, StabilityGrid sells available securities. The effective haircut grows with compound severity and accumulated system sale pressure, moderated by each institution's `market_depth`. The discount becomes an equity loss; sale proceeds become liquidity. An institution defaults when solvency is exhausted or its residual liquidity gap exceeds the scenario's asset-relative threshold.

Each new default then starts another round:

1. lenders recognize exposure × LGD × secured-recovery adjustment;
2. borrowers lose the funding-dependent portion supplied by a failed lender;
3. new cash gaps trigger another price-mediated sale;
4. newly insolvent or illiquid nodes become the next round's default set.

Reverse stress holds the scenario structure fixed and scans 256 severity points for the earliest target crossing before applying a local 24-pass bisection. This avoids assuming that every configured loss metric is globally monotonic; any detected non-monotonic region is reported. The resulting bracket is a deterministic threshold under the uploaded network and assumptions—not a probability or forecast.

More detail: [methodology](docs/METHODOLOGY.md).

## Use Cases

- Supervisory or internal financial-stability tabletop exercises.
- Bank treasury and risk-team exploration of deposit-run and funding feedback.
- Research or teaching on network contagion and reverse stress.
- Review of which source-network omissions would change an intervention plan.

## Five included fields

| Fixture | Main transmission mechanism |
|---|---|
| `regional_bank_web` | CRE loss, uninsured runoff, correspondent and dealer links |
| `digital_deposit_run` | Fast uninsured flight, settlement credit, money-fund repo |
| `repo_market_freeze` | Dealer funding withdrawal, CCP resources, pension repo |
| `insurer_bank_loop` | Duration loss, insurance recoverables, regional-bank facilities |
| `resilient_diversified_core` | Buffered comparison case with a non-default baseline |

All fixture entities and figures are synthetic. They are scenario-design examples, not representations of real institutions.

## BYOK AI explanation

Open **Provider uplink** to choose:

- offline mock (no key or network);
- OpenAI-compatible endpoints, including OpenAI, OpenRouter, and DeepSeek presets;
- Anthropic Messages;
- Gemini `generateContent`;
- a custom HTTPS endpoint or loopback HTTP relay.

The backend constructs a strict allowlist evidence pack and shows its preview and fingerprint before any external call. Raw institution rows, bilateral edges, CSV notes, imported files, credentials, and raw validation-warning text are excluded; warning context is reduced to non-identifying categories and counts. Network-derived summaries require explicit consent and remain locked to the completed task. The browser does not expose a free-form analysis chat; the response must pass a normalized JSON schema and is stored beside—never inside—the deterministic result.

Keys are held only for the request. Before any durable write, the complete adopted provider result is recursively scrubbed against the exact request key, including ordinary response fields such as text and model. Persisted provider errors use a small safe allowlist rather than raw upstream bodies. Remote custom URLs must use HTTPS; DNS is resolved and pinned, private/link-local/metadata targets are rejected, redirects are disabled, and response size is capped. Loopback HTTP remains available for an explicitly local relay. Error states distinguish invalid key, exhausted balance/quota, rate limit, unavailable model, timeout, unsafe URL, network failure, and malformed provider response.

Set `STABILITYGRID_MOCK=1` to force all AI calls through the offline mock.

## Local history and cancellation

Run checkpoints are stored in `~/.stabilitygrid/tasks.sqlite3` by default. Change the location with `STABILITYGRID_DATA_DIR`. A resumed task restores both source files and the complete analysis. API keys are not restorable: current writes strip credential fields and exact request-key echoes, while startup migration rewashes legacy bundle and error JSON.

AI explanations run as local background jobs. Cancellation and result adoption use one atomic state transition, so a cancelled job cannot later overwrite itself as complete. An already-open upstream socket may still finish remotely; cancellation guarantees that its result is not adopted.

All mutating local routes require the per-process CSRF token returned by the session endpoint, a loopback Host, same-origin request context, and JSON where applicable. Scenario overrides are revalidated against the same finite bounds as imported scenarios.

## Project Structure

```text
CSV + JSON
  └─ domain.ingest          schema reconciliation + data quality
      └─ domain.engine      capital + liquidity + fire sale + cascade
          ├─ domain.network directed graph diagnostics
          ├─ domain.reverse 256-point crossing scan + local 24-pass bisection
          └─ domain.actions action plan + decision record
                └─ app.http_app / SQLite checkpoints / exports
                       └─ optional app.ai_jobs → BYOK provider gateway
```

The API contract is documented in [docs/API.md](docs/API.md); security boundaries are documented in [docs/SECURITY.md](docs/SECURITY.md).

## Roadmap

Future work may add jurisdiction-specific capital stacks, collateral and derivatives modules, time-stepped management actions, scenario calibration packs, and configurable provider pricing for cost estimates. They are not current capabilities.

## Limitations

- This is a static-balance-sheet scenario model. It does not estimate probabilities, market prices, or endogenous management behavior.
- Results are only as complete as the uploaded bilateral exposure network; derivatives, intraday liquidity, collateral calls, guarantees, and off-balance-sheet commitments must be represented by the user.
- Capital is modeled as equity/RWA, not as a jurisdiction-specific regulatory capital stack.
- Deposit, LGD, funding, and haircut parameters are assumptions, not fitted forecasts.
- The systemic score is a prioritization signal, not a probability of default.
- The tool is decision support and education—not regulatory advice, a filing system, or an investment recommendation.

## License

MIT — see [LICENSE](LICENSE).
