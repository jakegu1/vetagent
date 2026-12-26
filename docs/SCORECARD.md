# Technical scorecard

Regenerate with `python bench/scorecard.py --write`. See the [technical decisions](DECISIONS.md).

## Measurements

| Source | Measure | Evidence |
|---|---|---|
| Offline | selected test suites | Passed · test_risk.py 1892 passed, 0 failed All passed · test_mcp.py 7370 passed, 0 failed All passed · test_http_telemetry.py 1038 passed, 0 failed All passed |
| Benchmark | false positive rate (healthy rated high) | 1.9% of 162 |
| Benchmark | false-block rate (liquid healthy rated medium or high) | 13.0% (20 of 154) |
| Benchmark | unknown rate (benchmark, cached upstreams) | 20.7% of 576 |
| Benchmark | dead cohort for recall | 30 cases (minimum 20, met) |
| Benchmark | pool identity match | 60% (313 of 521), 55 unverified |
| Production | unknown rate (production, served answers) | 95.1% of 1012, 2026-12-19 to 2026-12-26 |
| Production | production guards observed live | Limiter 429 after 61 calls · batch 11 messages returned HTTP 400 · probe checkout 7904b8d on 2026-12-26 |
| Archive | dates with pool files | 115 through 2026-12-26 |
| Coverage | checks by advertised chain | 39 / 72 applicable cells |

## How to read the evidence

- The [benchmark](../bench/results.md) uses cached responses. The [benchmark rows](../bench/results.json) cover base, bsc, ethereum. This EVM-only sample cannot establish a Solana error rate.
- Read recall alongside unknowns and the contract-only comparison in the benchmark. Pool identity compares the labelled pool with the assessed pool on the same chain. Different chains count as mismatches. Rows missing either verified identity leave the denominator.
- The [production window](../bench/production/verdicts.json) counts served assessments across risk levels. A rate requires at least 100 answers. The window end and the [guard probe](../bench/production/guards-probe.json) must each be at most 7 days behind the latest [pool archive](../bench/snapshots/) date. A file date does not establish uninterrupted collection.
- The guard probe records the first HTTP 429 and the response to an oversized batch (expected HTTP 400). The [offline suites](../tests/) check behavior separately.

## Risk dimension coverage

Each column is an advertised chain. [Coverage tests](../tests/test_coverage_matrix.py) check the engine against the [declared matrix](../bench/scorecard.py).

| Dimension | eth | bsc | base | arb | poly | op | avax | sol |
|---|---|---|---|---|---|---|---|---|
| sellability simulation | ✅ | ✅ | ✅ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ |
| buy / sell / transfer tax | ✅ | ✅ | ✅ | ⬜ | ⬜ | ⬜ | ⬜ | ✅ |
| liquidity depth | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| pair age | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| contract source published | ✅ | ✅ | ✅ | ⬜ | ⬜ | ⬜ | ⬜ | ➖ |
| upstream aggregator verdict | ✅ | ✅ | ✅ | ⬜ | ⬜ | ⬜ | ⬜ | ✅ |
| holder concentration | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ |
| mint / freeze authority | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ✅ |
| LP lock / burn | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ | ➖ |
| same-name token impersonation | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| deployer history | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ | ⬜ |

✅ covered · ⬜ uncovered · ➖ inapplicable or excluded after measurement. Only applicable cells enter the coverage denominator.
