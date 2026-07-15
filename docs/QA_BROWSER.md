# Browser QA — StabilityGrid

Date: 2026-07-15  
Result: **PASS (local)**

## Runtime and fixture

- Started the local server with `python server.py --host 127.0.0.1 --port 8050`.
- Exercised the application in Chromium through Playwright CLI at `1440 × 1000` and `390 × 844`.
- Used the bundled **Regional CRE repricing + uninsured runoff** fixture: 6 synthetic institutions, 13 directed claims, and one explicit scenario JSON.
- Ran the full deterministic stress, opened source/map/brief states, and generated the offline mock operator brief.
- No external AI provider was contacted. GPT Pro was not invoked.

## Checks performed

- Completed the local path from three input channels through asset shocks, deposit runoff, funding withdrawal, fixed-point fire sales, default propagation, network diagnostics, reverse stress, action orders, archive persistence, and bounded AI explanation.
- The completed map displayed 4 modeled defaults over 2 converged cascade rounds, the first-break bracket, directed network, capital/liquidity matrix, institution ledger, and five accountable actions.
- The mock AI brief repeated saved deterministic facts and the model boundary without recalculating them.
- At `390 × 844`, `documentElement.clientWidth`, `documentElement.scrollWidth`, and `body.scrollWidth` were all 390 pixels.
- Browser console after the full run: **0 errors, 0 warnings**.

## Captured evidence

- `docs/assets/stabilitygrid-overview.png` — final contagion map and buffer matrix at `1440 × 1000`.
- `docs/assets/stabilitygrid-demo.gif` — system intake → completed contagion map → bounded mock brief.

## Non-browser verification

- `python -m unittest discover -s tests -v`: **30 tests passed**.
- `python scripts/smoke.py`: **SMOKE OK**.
- `python -m compileall -q app domain server.py scripts tests`: passed.
- `node --check` over every JavaScript file under `web/`: passed.
- Repeated rejected-request guard regression: **20/20 passed** with an asserted `Connection: close` response.

This is local release evidence, not a production stress-test validation or public launch.
