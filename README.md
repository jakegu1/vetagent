# VetAgent

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="brand/logos/lockup-on-dark.svg">
  <img src="brand/logos/lockup-on-light.svg" width="235" alt="VetAgent">
</picture>

[![MCP registry](https://img.shields.io/badge/MCP%20registry-dev.vetagent%2Fvetagent-slategray)](https://registry.modelcontextprotocol.io/)
[![vetagent MCP connector – tool definition quality and endpoint health on Glama](https://glama.ai/mcp/connectors/dev.vetagent/vetagent/badges/score.svg)](https://glama.ai/mcp/connectors/dev.vetagent/vetagent)
[![License: MIT](https://img.shields.io/badge/License-MIT-slategray)](LICENSE)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-jakegu1-vetagent-2e360737/badge.svg)](https://www.tensorblock.co/mcp/servers/github-jakegu1-vetagent-2e360737)


**A pre-trade safety check for AI agents.** Before an agent buys, holds, or recommends
a token, it calls VetAgent and gets an actionable verdict — `low` / `medium` / `high` /
`unknown` — plus the specific signals behind it, instead of a wall of numbers to interpret.

Check a token address before acting on a pool alert. VetAgent reports liquidity across
eight chains. On Ethereum, BSC and Base, it reports available sell-simulation and tax
evidence and whether the simulation matches the displayed pool. On Solana it checks
token authorities and liquidity. An unavailable sell check is disclosed. Try one
address over MCP or HTTP without an API key.

Remote MCP endpoint: **`https://vetagent.dev/mcp`** · Landing page: **https://vetagent.dev**
Using it, or think it got a token wrong? **hello@vetagent.dev** — or open an issue.

```jsonc
// assess_token_risk("0x…", chain_hint="ethereum")
{
  "risk_level": "medium",
  "risk_score": 36,
  "confidence": "high",
  "signals": [
    {"severity": "ok",   "name": "Liquidity is adequate",     "category": "liquidity"},
    {"severity": "ok",   "name": "Simulation completed", "category": "honeypot"},
    {"severity": "warn", "name": "Contract is closed source", "category": "contract"}
  ],
  "recommendation": "Medium risk: \"Contract is closed source\" (contract) fired; no fatal signal. Review it, and liquidity, holder distribution and contract permissions, before deciding. Honeypot.is reports a completed simulation in another pool. This simulation did not verify selling in the displayed pool."
}
```

---

## Install

Nothing to install. It is a remote server: no package, no container, no API key, no
signup. Add one URL.

For Cline, follow the [Cline installation and connection check](llms-install.md#cline).

### Claude Code

```bash
claude mcp add --transport http vetagent https://vetagent.dev/mcp
```

### Claude Desktop

Open **Customize → Connectors**, choose **Add custom connector**, and enter
`https://vetagent.dev/mcp`. Choose **No sign in** if asked, then enable the connector
in your conversation. An organization owner may need to add it first in a managed
workspace. See [Claude's remote connector guide](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).

### Cursor

Add this to your project's `.cursor/mcp.json`, merging with existing servers:

```json
{
  "mcpServers": {
    "vetagent": {
      "url": "https://vetagent.dev/mcp"
    }
  }
}
```

### Python

Use the [Python MCP quickstart](https://vetagent.dev/api#python-mcp) to list the tools
and make a read-only WETH lookup with the official SDK.

### Plain HTTP

The same engine answers without an MCP client. Include the chain when you know it:

```bash
curl 'https://vetagent.dev/assess/0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2?chain_hint=ethereum'
```

### Check the endpoint

Three tools should come back:

```bash
curl -s -X POST https://vetagent.dev/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

See [`llms-install.md`](llms-install.md) for the version written for an agent doing the
installing, and [`docs/AGENT-INTEGRATION.md`](docs/AGENT-INTEGRATION.md) for how to use
the output once connected.

---

## `unknown` is not `low`

This is the single most important thing to know about the output.

VetAgent is **fail-closed**. When a check cannot run — an upstream is down, a
buy/sell simulation fails, no liquidity data comes back — it returns `unknown` and
lists exactly what was missing in `evidence.data_gaps`. It never substitutes an
optimistic middle value, and it never sizes a position for you.

`confidence` measures **how complete the input data was**, not how safe the token is.

A risk tool that honestly says "I don't know" is useful. One that guesses is not.

---

## Tools

| Tool | What it does |
|---|---|
| `assess_token_risk(address, chain_hint?, verbose?, require_requested_network?, reference_pool_id?)` | Full risk profile: liquidity depth, pair age and same-ticker impersonation on all eight chains; sellability simulation, taxes, contract permissions and upstream aggregate verdicts on Ethereum, BSC and Base; mint/freeze authority and Token-2022 extensions on Solana. On Solana, holder concentration is reported only when RugCheck supplies a holder list; missing lists remain a coverage gap. |
| `get_token_liquidity(address, chain_hint?, comparison_context?, include_known_address_balances?, include_other_markets?, market_ref?)` | Liquidity snapshot with optional market comparisons and exact rechecks of listed markets. The optional balance check reports the selected pool and canonical zero/dead addresses as shares of supply at a fixed block on Ethereum, BSC and Base. See the [API guide](https://vetagent.dev/api). |
| `find_new_hot_pools(chain?, limit?, listing?)` | Default `mixed` scans new then trending. For active pools use `listing=trending`. Optional `min_liquidity_usd`, `min_volume_24h_usd` and `require_activity_both_windows` filter the observed list before the limit. Optional `trade_activity` counts buys plus sells in the last hour and the preceding five hours for each pool. Inspect these counts alongside age, current liquidity and volume. These observations do not establish sustained funding, exit availability or safety. Discovery only — **not a safety endorsement** |

Pass `chain_hint` whenever you know it. Ethereum forks such as PulseChain inherit
contract addresses, so the same address exists on multiple chains with wildly
different prices. The hint is a preference and the returned assessment can cover
another network. Set `require_requested_network=true` with a supported `chain_hint`
when your integration needs a refusal for an unconfirmed or different network.
In that mode, add `reference_pool_id` to compare your pool separately with the
displayed market and the simulator's reported venue in `evidence.reference_pool`.
This checks identity only. It cannot select the venue or confirm a sale.

Full agent-facing contract: [`docs/AGENT-INTEGRATION.md`](docs/AGENT-INTEGRATION.md).

---

## Accuracy benchmark

Most token-risk tools publish a feature list. We publish **our error rates and the
method behind them** — including the parts that do not work yet — against labels
produced by data sources **the engine does not read**.

What is measured today: a **1.9% false positive rate** on 162 healthy tokens, a
**13.0% false-block rate** (20 of 154 liquid healthy tokens rated medium or high, which an
agent will also refuse), a
**20.7% unknown rate**, and **21.2%** of GoPlus-tagged centralised tokens rated high -- almost all abandoned pools holding cents, not USDT, which is rated low.

What is **not** measured yet: **recall you could rely on**. Sampling has turned up 30 dead tokens in 576,
because every public source ranks by liquidity and rugged pools fall off the listing
entirely, and the adversarial cohort is 17 contracts. Recall on those two small cohorts is
published in `bench/results.md` beside a contract-signals-only column, because most of
what they catch is an empty pool rather than a hostile contract. A population-level
detection rate waits until the daily snapshot archive matures enough to supply a real cohort. An earlier version of this section claimed "measured recall",
which the benchmark file itself contradicted.

→ **[`bench/results.md`](bench/results.md)** — current numbers, method, and known limits.

Why it is built this way:

- **Independent labels.** If the benchmark labelled tokens using honeypot.is — which
  the engine reads — it would only measure whether VetAgent can relay honeypot.is.
  Labels come from realized market outcome (price/volume history) and from GoPlus,
  which is deliberately held out of the engine.
- **A runtime assertion, not a promise.** The benchmark records every endpoint each
  side touched and **fails the run** if the two sets intersect. A circular benchmark
  is worse than none, so it is made structurally impossible rather than documented.
- **An ablation column.** A token that already collapsed has ~zero liquidity today, so
  flagging it is close to tautological. Results are therefore reported twice: with all
  signals, and with only contract signals kept (liquidity, lifecycle, pool-age and
  impersonation signals removed). The gap is what the engine
  actually contributes beyond the obvious.
- **`unknown` rate reported alongside recall.** A tool that answers `unknown` to
  everything has perfect recall and zero value.

<!-- benchmark-reproduction:current:start -->
The benchmark uses the pinned logical clock 2026-09-21T02:00:00Z. Use an isolated
working copy and a matching local cache for reproduction:

```bash
python bench/run_benchmark.py --replay
```

Replay makes no network requests. A missing answer returns exit 4, lists missing URLs,
and leaves existing result files unchanged. A complete replay can write
bench/results.json and bench/results.md. The cache is not tracked or published with
this repository; a fresh clone is not guaranteed to reproduce the published figures.

Plain run mode can fetch missing answers and write dated cache entries. An intentional
refresh uses `python bench/run_benchmark.py --fill missing-urls.txt` with a reviewed explicit
HTTPS URL list; it deduplicates the list and skips usable recorded entries. Run a
separate --replay afterwards. A pinned logical clock is not a historical measurement
of upstream state: new answers can change the results.
<!-- benchmark-reproduction:current:end -->

---

## Tests

```bash
python tests/test_risk.py               # engine regressions, offline, real upstream snapshots
python tests/test_mcp.py                # MCP protocol conformance
python tests/test_upstream_contract.py  # live: every path risk.py reads, against a measured baseline
```

Every case in `tests/` is pinned to a defect that actually reached production.

The contract test earns its keep: VetAgent's worst bug was reading
`simulationResult.isHoneypot` when honeypot.is puts that flag in `honeypotResult`.
The key did not exist, the lookup returned `None`, it was read as `False`, and the
honeypot check silently passed **every token it was ever asked about**. No mocked test
could have caught that — only one that calls the real API and asserts the shape.

**Rule for this repo:** a commit that claims to fix something ships with a test that
was red before it.

---

## Architecture

Cloudflare Python Worker, no heavy dependencies.

```
src/
  entry.py        HTTP routing (entry class must be named Default)
  risk.py         risk engine — assess / liquidity / new_pools
  mcp_server.py   hand-written streamable-http MCP endpoint (JSON-RPC 2.0)
  landing.html    landing page
bench/            accuracy benchmark (independent labels + ablation)
tests/            regression, protocol, and upstream-contract suites
docs/             agent integration guide, handoff, MCP registry manifest
```

The MCP endpoint is hand-written rather than using the official `mcp` package: that
package pulls in `pydantic`'s C extensions, which do not install on Cloudflare Python
Workers. Plain JSON-RPC turned out to be smaller and fully client-compatible.

## Data sources

| Source | Used for |
|---|---|
| DexScreener | pairs, price, liquidity, volume, pair age |
| GeckoTerminal | liquidity fallback, new/trending pools |
| honeypot.is | buy/sell simulation, taxes, aggregate risk, contract openness -- Ethereum, BSC and Base only |
| RugCheck | Solana rug score, mint/freeze authority, Token-2022 extensions. On Solana, holder concentration is reported only when RugCheck supplies a holder list; missing lists remain a coverage gap. |

Identified liquidity-pool accounts are excluded when matching identities are available;
otherwise the reported share may include pools. This check is unavailable on EVM.

GoPlus is **not** used by the engine — it is reserved as the benchmark's held-out
oracle. Adding it to the engine requires giving the benchmark a new independent
labeller first, or the accuracy numbers stop meaning anything.

## Where things are written down

Product and development references:

| Document | Answers |
|---|---|
| `README.md` (this file) | What is this, how do I call it |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Why is it built this way, and **what enforces each rule** |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) | Reproduce checks and preserve engineering invariants |
| [Brand assets](brand/BRAND.md) and [interface design](brand/DESIGN.md) | Choose an official asset, theme or component and verify a visual change |

Why a change was made lives in the commit message, which is immutable and attached
to the diff. Why a line of code looks odd lives in a comment next to that line.
Neither gets copied into a document, because a copy rots without anyone noticing.

## Scope

VetAgent reports **observable on-chain risk**. It is not financial advice, it does not
size positions, and it cannot see off-chain risk — team behaviour, social engineering,
or a rug executed through governance. Treat `low` as "no fatal signal found in the
checks that ran", never as "safe to buy".

## License

MIT — see [`LICENSE`](LICENSE).
