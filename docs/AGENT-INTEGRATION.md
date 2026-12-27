# 🤖 VetAgent — AI Agent Integration Guide

VetAgent is a **token risk intelligence MCP server** for AI agents. Before an agent buys, holds, or researches a crypto token, it can call VetAgent to get an **actionable risk verdict** (`low` / `medium` / `high` / `unknown`) — not a pile of numbers to re-interpret.

> **`unknown` is a verdict, not an error.** It means a critical check could not run. It is **not** a low-risk result and must never be used to justify a trade. The server is fail-closed on purpose: an agent acting on a confident wrong answer is worse than one that reads "I could not tell".

> ⚠️ Intelligence aid only. **Not investment advice.** Data comes from public on-chain/exchange sources. Liquidity figures are indicative (not true TAM of capital); sell simulations cover Ethereum, BSC and Base.

VetAgent reports liquidity across eight chains. On Ethereum, BSC and Base, it reports
available sell-simulation and tax evidence and whether the simulation matches the
displayed pool. On Solana it checks token authorities and liquidity. An unavailable
sell check is disclosed.

---

## 🔌 Remote MCP Endpoint (no local install)

> Building on this? **hello@vetagent.dev** reaches a person, and the maintainer will tell you before anything changes under you.

No tool requires an `X-MCP-Client` header. The usage writer recognizes only a fixed set
of labels. An unrecognized external name leaves the client field empty. Standard
`clientInfo` metadata on `initialize` applies only to the handshake. Keep personal
details, credentials and query data out of both fields.

Connect directly over MCP-over-HTTP to the endpoint:

```
https://vetagent.dev/mcp
```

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

Use the [Python MCP quickstart](https://vetagent.dev/api#python-mcp) for installation,
tool discovery, and a first read-only liquidity lookup.

### Plain HTTP

The same engine answers without an MCP client. Include the chain when you know it:

```bash
curl 'https://vetagent.dev/assess/0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2?chain_hint=ethereum'
```

---

## 🧰 Tools (3)

| Tool | What it does |
|---|---|
| **`assess_token_risk(address, chain_hint?, verbose?, require_requested_network?, reference_pool_id?)`** | Core. Aggregates multi-chain liquidity / contract safety (honeypot or rug check) / pool freshness into a structured risk verdict + agent recommendation. |
| **`get_token_liquidity(address)`** | Best-pair liquidity snapshot: price, 24h volume, cross-chain count. |
| **`find_new_hot_pools(chain, limit, listing)`** | Scan a chain (default `solana`); `listing` defaults to `mixed`, or select `trending` for active-pool discovery. |

### Example: `assess_token_risk`
```json
{
  "address": "0x7D1A...",
  "risk_level": "medium",
  "risk_score": 36,
  "signals": [
    {"severity": "ok",   "name": "Liquidity is adequate", "category": "liquidity"},
    {"severity": "ok",   "name": "Simulation completed", "category": "honeypot"},
    {"severity": "ok",   "name": "Established pair", "category": "freshness"},
    {"severity": "warn", "name": "Contract is closed source", "category": "contract"}
  ],
  "recommendation": "Medium risk: \"Contract is closed source\" (contract) fired; no fatal signal. Review it, and liquidity, holder distribution and contract permissions, before deciding. Honeypot.is reports a completed simulation in another pool. This simulation did not verify selling in the displayed pool.",
  "confidence": "medium"
}
```

**Routing guidance for an agent:**

| `risk_level` | What it means | What the agent should do |
|---|---|---|
| `high` | A fatal or high-severity signal fired | Reject the automated path and surface the specific signals |
| `medium` | Real risk signals present, none fatal | Route to manual review |
| `low` | No fatal signal found across the checks that ran | Continue normal evaluation; this is not a safety guarantee or order permission |
| `unknown` | **A critical dimension could not be checked** | Retry only with valid infrastructure/mixed retry guidance; otherwise abstain. Never use it to justify a trade |

For an assessment limited to an explicit supported network, set
`require_requested_network: true` in MCP arguments or the REST POST body, or
`require_requested_network=true` in the REST GET query along with `chain_hint`.
A scope refusal is HTTP 422 with code `assessment_scope_unconfirmed` on REST.
On MCP it is a tool error beginning with `assessment_scope_unconfirmed:`. A
verified same-network reply follows the ordinary verdict contract, including unknown.
Omitting the option preserves the network preference behavior.

`confidence` measures **how complete the input data was**, not how safe the token is.
`evidence.data_gaps` lists exactly which checks could not run and why.
The recommendation names the simulation provider and its relation to the displayed
pool, or attributes past sells to market data when that is the available observation.
For the caller's wallet and amount, execution remains unverified.

### Passing discovery results to assessment

For active-pool queries, select the existing trending listing before applying the limit:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"find_new_hot_pools","arguments":{"chain":"base","limit":10,"listing":"trending"}}}
```

HTTP uses the same option: `GET /new-pools?chain=base&limit=10&listing=trending`.
Omitted or explicit `mixed` keeps the original new-first merged result and response fields.
`trending` fetches only that listing and adds `listing: "trending"`; `scanned` counts its
distinct pools before the limit. Its `ok` means that selected list was observed, including
an empty list. A failed selected listing is an error, never a substitution with new pools.
Mixed `ok` still means both listings answered; `partial` means only one did.
Inspect `pool_age_days`, current `liquidity_usd` and `volume_24h_usd`; missing values are
unknown. Optional `min_liquidity_usd` and `min_volume_24h_usd` are inclusive finite
nonnegative amounts. `require_activity_both_windows: true` requires at least one
trade in the last hour and the preceding five hours. These filters apply after
deduplication and before the result limit. When filters are active, `matched_count`
counts matching observed pools before the limit and coverage still describes the
source listings. REST uses query parameters with the same names.
Trending, age and one liquidity observation do not establish sustained funding,
exit availability or safety. Discovery adds no assessment or ranking.

For valid EVM pool addresses (20 bytes), EVM pool IDs (32 bytes), and Solana base58
pool addresses, each row's `pool_id` retains the complete value, case and matching
network prefix supplied by the listing. Other values keep the existing escaped
display limit of 64 input characters plus an ellipsis; treat them as display text,
not complete identities. A pool ID identifies the discovered pool, not its base token.

Each usable `find_new_hot_pools` row includes `assessment_args`, containing exactly
`address` and the canonical `chain_hint` of the selected discovery network. Pass this
object unchanged as the arguments to `assess_token_risk`, preserving the selected
chain preference. When the initial listing contains only other chains, VetAgent checks
the preferred chain before using a market from another network. A synthetic Base row
can supply these arguments:

```json
{"address": "0x1111111111111111111111111111111111111111", "chain_hint": "base"}
```

`assessment_args` is absent when the base token address is invalid, missing, or belongs
to the wrong address family, or the selected network has no supported assessment chain. Do not guess from the pool name or
ID, and do not silently fall back to an address-only assessment. Discovery itself makes
no assessment call. Before using the answer for the discovered target, require returned
`evidence.chain_searched` to match `assessment_args.chain_hint`. The search scope can
come from the hint when no market is observed, so check the market evidence as well.
When `network_selection` is present, it reports the requested scope, observed market
and outcome of the extra lookup. A foreign market can still return a rating for its
own network, named in the recommendation. Assessment selects a primary pool of its own.

To recheck the discovered pool, pass its optional `liquidity_args` unchanged to
`get_token_liquidity`. It contains the base token `address`, canonical `chain_hint`,
and a `market_ref` from the provider that listed the pool. With HTTP, use
`GET /liquidity/{address}` with `chain_hint`, `market_source` and `pool_id`, and set
`market_dex` when the reference includes `dex`. Check `market_selection` for the
result of the exact-pool lookup. Rows with incomplete or conflicting pool identity
may omit `liquidity_args`.

The [discovery page](https://vetagent.dev/tools/find-new-hot-pools) offers these
checks per row. A GeckoTerminal source failure can be followed by one explicit
CoinGecko observation retaining the same network, token, pool ID and specified
venue. Keep the original failure and the other source's reading separate.
For a token risk check against a known pool, add `require_requested_network=true`
and `reference_pool_id` to a copy of `assessment_args`. Use a complete unprefixed
ID on that network, for example `liquidity_args.market_ref.pool_id` when available.
Use a 20- or 32-byte hex ID on EVM or a case-sensitive base58 ID that decodes to
32 bytes on Solana. Do not substitute a shortened display value or a composite
market ID. Supply all fields together in MCP arguments, the JSON body of
`POST /assess`, or the query of `GET /assess/{address}`. Prefer POST to keep
addresses out of URLs. Assessment refuses pool selectors such as `pool_id`,
`market_ref` and `market_id` with HTTP 400 or an MCP tool error.

Example MCP arguments or POST body with synthetic identifiers:

```json
{"address":"0x1111111111111111111111111111111111111111","chain_hint":"base","require_requested_network":true,"reference_pool_id":"0x2222222222222222222222222222222222222222"}
```

After checking that the discovered row has `assessment_args`, use the existing local
adapter to enforce the returned-chain check:

```python
from examples.assessment_policy import route_mcp

args = discovered_row["assessment_args"]
request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "assess_token_risk", "arguments": args}}
# Send request with your existing MCP transport and retain its actual status and envelope.
advice = route_mcp(response_envelope, actual_http_status,
                   expected_chain=args["chain_hint"], expected_address=args["address"])
```

### Consuming permission evidence

The `assess_token_risk` output schema in `tools/list` describes the optional
`evidence.owner_powers` object. It can be absent, including on non-EVM assessments;
other evidence remains available. Compact and verbose responses carry the same
permission observations.

A synthetic bytecode match can produce this object:

```json
{
  "evidence_basis": "bytecode_selector_match",
  "matched_selectors": {"can mint new supply": ["d5391393"]},
  "current_authority": "not_checked",
  "powers": ["can mint new supply"],
  "found_none": false,
  "scan_is_incomplete": true,
  "is_proxy": false,
  "selectors_dispatched": 1,
  "bytecode_bytes": 6
}
```

`d5391393` is the selector for `MINTER_ROLE()`, a role getter. The legacy label
`can mint new supply` and the `bytecode_selector_match` basis describe code indicators,
not verified callable actions or present control. `matched_selectors` maps existing
labels to unique lowercase eight-hex selectors. `current_authority: "not_checked"`
means authority, activation and reachability were not observed. Do not turn these
labels into a claim that someone can currently exercise the named power.

`found_none: true` means an incomplete scan found no mapped selector; it does not prove
that permissions are absent. `is_proxy: true` flags a proxy-wrapper indicator, and any
wrapper matches do not establish the implementation's permissions. The scanner does
not follow that indicator to audit the implementation.

A failed RPC observation instead produces, for example:

```json
{"unavailable": "rpc error response", "current_authority": "not_checked"}
```

This is a failed observation, not a completed no-match scan. Success fields can be
absent; do not fill them with empty matches or infer a successful permission check.
Continue to consume the returned verdict and signals; an informational signal can
contribute to the existing score.

### Solana Token-2022 transfer fees

When RugCheck reports a transfer-fee configuration, `evidence.token2022` lists the
older and newer periods in that order. `transfer_fee_bps` contains the reported rates
in basis points. `transfer_fee_max_raw_exact` contains the caps in smallest token
units as decimal strings. Read these strings with `BigInt` in JavaScript when exact
amounts matter. A `null` entry means the report did not establish that value for the
period. The legacy numeric `transfer_fee_max_raw` is present when both caps are readable.
The schedule does not establish which period is active or what a specific sale would pay.

### Market and simulation pool correspondence

When the final displayed market has a verifiable identity on a supported chain,
`evidence.best_pair.pool_id` gives its complete ID in both assessment modes. EVM IDs
contain 20 or 32 bytes of hex. Solana IDs decode to 32 bytes and retain their case.
The field is omitted when the source does not establish the pool's identity.
`evidence.best_pair.dex` identifies the trading venue when available.
`evidence.liquidity_source` identifies the market data provider.

A high-risk assessment may report zero USD liquidity estimates for its observed pool
scope. The legacy `evidence.pools_all_empty` field counts those estimates. A single
verified pool with a provider-reported zero can appear as `evidence.best_pair` with
`liquidity_usd: 0`. Reserves, a completed simulation and an executable quote for a
customer's amount are separate observations. Missing estimates remain unavailable.

`evidence.pool_link` is `same`, `different`, or `unknown` in both assessment modes.
It compares the final displayed market with the venue declared by the simulator response
the engine retained. `same` means those chain/pool identities match; `different` means the
comparable identities differ; `unknown` means the comparison could not be established.
The caller's pool is outside this two-way comparison. Even when `pool_link` is `same`,
that discovered pool may differ from both the displayed market and the simulator's venue.
It does not establish that the discovered pool was simulated, a successful simulation,
safety, or an exit for a particular wallet or amount. A failed simulation can still identify its venue; read
`evidence.honeypot.simulation_success` separately.

When `reference_pool_id` is supplied, `evidence.reference_pool` gives the reference
`chain` and `pool_id` and compares it separately to `assessment_market` and
`simulator`. Each has a `relation` and an observed `pool_id` (null for `unknown`).
Both can say `different` while `pool_link` is `same`. Simulator comparison requires
a 20-byte reference and a qualified venue on Ethereum, BSC or Base. Missing or
conflicting simulator identity leaves that side unknown. This comparison only
checks IDs. It cannot select a pool, verify token membership or change the rating.
If a workflow requires a sale simulation in a specific pool, require a matching
simulator ID and simulation completion separately, even on a `low` result.

A completed general simulation can coexist with a warning from Honeypot.is's separate
holder analysis. `evidence.honeypot.holder_analysis.holders` is the sample size.
`failed` counts reported sell-test failures, while `siphoned` counts holders the
provider flagged for possible unauthorized token transfers. `pool_link` describes
the general simulation's venue. The holder counts give no separate pool attribution,
and market sells record completed trades without verifying other wallets' exits.
[Honeypot.is holder analysis](https://docs.honeypot.is/ishoneypot#holder-analysis)

With `verbose=true`, `evidence.pool_link_details` gives the complete `market_pool` and
`reported_pool` when available, along with their chains and any pool ID actually sent in the
request. `policy_chain` is the
existing engine's validation and coverage context, not an observed chain. Missing facts
are null. Unknown reasons describe missing, invalid or conflicting identity; they do not
change the risk verdict or add a scoring gap. Chain conflicts take precedence over pool
conflicts, rejected identity, missing market/simulation, and missing or invalid identifiers.

The default simulator call lets its upstream choose a pool. A later explicit retry can ask
for another pool, but that request does not prove the response identified it. `adopted_response`
names the retained default or retry response; the optional `retry` object records a retry
even when it was rejected. A rejected retry cannot replace the original response's identity.
After a clean sale, the existing market logic may promote a different displayed pool: the
correspondence compares against that final market, not the earlier depth winner. For example,
a retry can report the requested pool while `pool_link` is `different` from the final market.

Comparisons use complete validated identities. EVM hex case does
not distinguish identities; conflicting aliases or absent chain declarations never prove
`same`, and requested/hinted identity does not fill a missing source declaration. The legacy
verbose display field `evidence.best_pair.pair_address` keeps its 48-character limit plus an
ellipsis. Use `pool_id` and the chain for exact identity across responses.

For a native liquidity recheck, call `get_token_liquidity` with the address and optional
`chain_hint` as usual. A usable first snapshot includes a compact `comparison_context`,
even if the caller has not asked to compare yet. On a later call, pass that array unchanged
as the `comparison_context` argument. No file or comparison code is needed; an agent can
keep the returned context in the conversation. Send `[]` to start with no prior observations.
The response's `comparison` reports the before/after reply times, USD estimates and signed
`change_usd` when a comparison is possible. Calls without the argument remain snapshots
and omit `comparison`.

`checked_at` is the reply time. `market_retrieved_at` gives the local retrieval time
of the selected estimate, including an estimate served from cache. It does not describe
an exchange trade timestamp. If the selected
retrieval cannot be confirmed to follow the matching baseline's reply (including its
reported time precision), `no_new_market_data` retains that baseline without a delta.
If the retrieval time itself cannot be verified, `market_time_unconfirmed` leaves the
history in place. A later retrieval can legitimately report the same USD estimate.

For liquidity, `chain_hint` is a network preference. When the initial listing contains
only other networks, VetAgent asks for the requested network's DexScreener listing
before reporting another market. The optional `network_selection` identifies the
requested network, the returned scope when known, and the lookup result.
`lookup: "empty"` means that listing returned no pairs. `"unconfirmed"` covers failures,
stale fallback and responses without usable scope evidence. Incompatible address formats
are reported as `"incompatible_address"`. A reply with `status: "different"` inside
`network_selection` carries another network's estimate and cannot update the selected
network's baseline or produce its change.

The context contains at most eight observations and accepts at most 8192 UTF-8 JSON bytes.
Each observation has `status`, `address`, `best_pair_chain`, `source`, `checked_at`,
`liquidity_usd` and one identifier, either `best_pair_address` or `best_pair_market_id`.
Balancer market observations also carry `best_pair_dex: "balancer"`.
An identified single-market `drained` reply
can be used like an `ok` reply when its provider explicitly reports a numeric zero.
A recheck can compare a drop to zero, a recovery from zero, or two reported zeros.
An identified `unpriced` Balancer observation carries a null USD estimate. It can
show a market change while leaving any earlier dollar baseline available for future rechecks.
Invalid context is refused before the current upstream request. The latest strictly
earlier observation with the same token, chain,
complete pool or market ID, provider and market venue is selected, even when the immediately
preceding reply used another provider. A delta requires a USD estimate from both observations. EVM identities compare
without case; Solana identities preserve case and must decode to 32 bytes. Missing identity,
invalid reply time or amount, error responses and stale fallback cannot become baselines.

`pool_transition` separately reports whether the latest prior observation of this token and
chain selected another pool. If the caller returns to an older pool, a comparison can use
that pool's older baseline while `pool_transition.status` is `changed` and
`baseline_is_latest_observation` is false. Tied times across pools produce `ambiguous`,
rather than an invented order. Observations at or after the current reply time are excluded
as baselines and counted in `nonprior_observations`. Returned context keeps the newest
observation per pool or market/provider, with unpriced observations held alongside the
latest USD estimate for that market. The most recently observed markets are kept first
when capacity is limited. `context_evicted` discloses any capacity eviction.
It is bounded client observation (`baseline_origin: client_observation`),
not a signed service record or verified historical reserve measurement. No server-side
history is stored and comparison adds no upstream requests.

The homepage's **Recheck liquidity** button performs this round trip and keeps up to eight
observations in browser storage, including across reopening and provider alternation.
It sends only the current token's observations, scoped to the selected network when
specified. EVM token addresses match without case; Solana addresses preserve case.
Other tokens' observations stay local and are merged with the response under the same
eight-observation total cap.
Reopening prefills the most recent saved token and its observed network without sending
a query. Clearing returns the inputs to the original example.
**Clear saved observations** removes that local history. Storage failures are shown and
leave a page-only comparison available. The risk assessment button remains independent.

For two saved liquidity replies, the standard-library local example remains available:

```sh
python -B examples/liquidity_compare.py before.json after.json
```

Each input file contains one successful REST `/liquidity/...` JSON response object,
or the extracted MCP `result.structuredContent` object, with `status: "ok"` or an
identified `status: "drained"` and numeric zero.
Supply the earlier reply first. The example verifies chain, target token, complete pool or
market identity, data provider and reply times given as full ISO dates with seconds and
a known valid timezone offset (`Z` or `+/-HH:MM`).
Only comparable finite nonnegative USD estimates yield `before_usd`, `after_usd` and
`change_usd`. Changed identity/provider, missing facts, stale fallback or invalid order
returns `not_comparable` with a reason and no change. Old truncated IDs are refused.
`checked_at` is reply time, and data can be cached. With retrieval evidence the example
also checks that the selected estimate is newer, as in a native recheck. An established
repeat at a tied reply time reports `no_new_market_data`. Older saved files without
retrieval evidence continue to compare strictly by reply time. The example performs no
network calls.

`get_token_liquidity` includes `best_pair_address` on `ok` results when the selected
pool has a complete valid identity. A `drained` result includes the pool ID, chain and
provider only when a single pool can be identified and the source reports zero directly.
Multiple drained pools, an estimate capped to zero, and older drained replies without
those fields cannot be used as single-pool baselines. EVM IDs retain all 20 or 32 bytes.
Solana base58 IDs retain case and decode to 32 bytes. Missing, malformed or contradictory GT resource/address
identity is omitted. `source` is the data provider. `best_pair_dex` identifies the trading
venue when available. For a CoinGecko or GeckoTerminal result it comes from the verified
pool record and is omitted when the venue cannot be established.

For an Ethereum Curve or Balancer market with a verified three-part DexScreener ID, the reply uses
`best_pair_market_id` in place of `best_pair_address`. Carry the full value unchanged for
rechecks. The trading venue and both token addresses distinguish the market.
The ID is for quote history only. Do not use it or its components as a contract address,
balance account or simulator pool. A prior observation of this kind is identified by
`previous_market_id` in `pool_transition`, with `previous_market_dex` present for Balancer.

Optional `trade_activity` contains `trades_last_1h` and `trades_prior_5h`, buys plus sells
in two disjoint windows from the same selected market row. Raw integer zeros remain zero;
missing, non-integer or inconsistent windows are omitted. This tool does not
call a simulator or return a simulation correspondence. Its selection can differ from an
assessment's conservative market when sell evidence is missing; compare the disclosed
context without treating a liquidity snapshot as simulated exit depth.

On a priced liquidity result, `target_token_trades` gives the provider-reported trades
of the requested token when the market identity, both token addresses and counts are confirmed.
The fields are `buys_last_1h`, `sells_last_1h`, `buys_prior_5h` and `sells_prior_5h`.
Each window adds up to its corresponding `trade_activity` total. The same fields can appear
on each compared market, using that market's own observation. A total may be available
without a direction. The counts describe reported transactions. Whether a particular wallet
can sell a given amount requires separate evidence.

Set `include_other_markets: true` in MCP or use `include_other_markets=true` on
`GET /liquidity/{address}` to compare markets in one lookup. When available,
`market_comparison` lists the current market first, then up to two verified alternatives
from the same returned chain and data provider, ranked before USD liquidity is
rounded to the primary estimate's display precision.
`eligible_other_markets` counts qualified alternatives within the fetched listings,
and `shown_other_markets` counts those included. Unavailable results give a reason
in place of counts.

Each row uses a complete `pool_id` or a provider-specific `market_id`, and identifies
the trading venue and paired asset when known. `price_usd` is for the queried token,
including when it is the quote asset. Retrieval time and stale-cache status apply to the
row's own listing. Each estimate and its trade counts describe that market alone.
Continue to pass `comparison_context` unchanged for historical rechecks of selected markets.

Use `market_ref` to recheck one of these markets. Pass its returned `chain`, `source`,
and either the full `pool_id` or the full `market_id` with its `dex`. Include the
reported `dex` for a pool when you want the venue checked too. A supplied `chain_hint`
must agree with the market's chain. In REST, use the existing `chain` or `chain_hint`
parameter with `market_source`, `pool_id` or `market_id`, and `market_dex` as applicable.

`market_selection.status` is `matched` when the normal listing confirms the same
market, including a confirmed market that now lacks a usable estimate. An
`unavailable` selection carries a reason and leaves the prior market baseline
available for a future recheck. The lookup can match eligible markets beyond the
two displayed alternatives. Exact rechecks read the requested provider's existing
listings. A missing or failed provider yields `source_unavailable`.
`market_not_observed` means the market did not appear in the usable listing.
Conflicting or incomplete identity evidence can yield `identity_unconfirmed`.
An old cached quote can be displayed with its original retrieval time. It does
not update the comparison baseline.

Set `include_known_address_balances: true` in MCP, or add
`include_known_address_balances=true` to `GET /liquidity/{address}`.
The separate `known_address_balances` result describes balances reported by
the token contract for the selected pool address and the canonical zero and dead
addresses on Ethereum, BSC and Base. Check its own `status` and each address's
`status`. Verified results identify the rechecked block, with decimal-string
`block_number`, `total_supply_raw` and `balance_raw` values. `supply_percent` has
six decimal places, with `<0.000001` for a smaller positive share. A 32-byte pool
ID does not identify an individual holder address. This observation does not
establish ownership, locks, burns, or a holder ranking.

### Reported single-sale quantity limit

Both assessment modes may include `evidence.max_sell`, attributed to the adopted
Honeypot.is simulation with `scope: "simulated_transaction"`. Its `amount` is an exact
nonnegative uint256 decimal string and `unit` is `token_smallest_unit`: the smallest units
of the assessed token, not the other asset in the pair. Compare intended raw quantities
using integer arithmetic, without converting the string to a floating-point number.
For a token with eight decimals, `"996"` represents 0.00000996 tokens. An intended raw
quantity of 997 exceeds that reported cap; a smaller quantity is not an execution guarantee.

The fact is omitted without a displayed market. It retains `pool_link`: `different` or
`unknown` does not establish a limit for the displayed market. It can coexist with
honeypot warnings and does not change the risk
verdict. Missing, invalid or unreported quantities are omitted, never interpreted as
unlimited. The upstream's display amount and paired-asset quantities are not substituted.
See the [Honeypot.is simulation result](https://docs.honeypot.is/ishoneypot#simulation-result).

### Local response-routing example

`examples/assessment_policy.py` consumes existing JSON and returns only `action`, `reason` and
`retry_after_seconds`. It sends no request, waits for no retry, stores no input and places no
order. Every returned action is response-handling advice; none authorizes a trade.

These commands are fully local and need no token address or credentials:

```sh
echo '{"risk_level":"medium"}' | python -B examples/assessment_policy.py --transport http
echo '{"result":{"structuredContent":{"risk_level":"unknown","unknown_kind":"infrastructure","next_action":"retry","retry_after_seconds":30}}}' | python -B examples/assessment_policy.py --transport mcp
echo '{"risk_level":"low"}' | python -B examples/assessment_policy.py --transport http --http-status 429
```

The last example abstains because the transport status is not 200, even though the fixture body
claims low risk. The optional `--http-status` works for both HTTP and MCP; it accepts exactly
three ASCII decimal digits from 100 through 599. Its default 200 is a local fixture convenience.
Real integrations must supply the actual HTTP status through this option or the existing
`route_http(payload, http_status=200)` / `route_mcp(envelope, http_status=200)` Python parameter.
Every non-200 status abstains; the example does not infer retry advice from transport failures.
A present HTTP
payload error or MCP top-level error wins even when null. MCP uses only `structuredContent`,
requires dictionary result/content, and accepts a present `isError` only when exactly false.
It never parses text content as a fallback or handles a batch envelope as a single response.

An infrastructure/mixed unknown advises retry only when `next_action` is exactly `retry` and
the delay is an exact non-boolean integer from 1 through 2147483647. The existing `coverage`
kind covers any unknown without a temporary failure and calls for abstention. When
`evidence.sell_evidence_conflict` is true, keep automated actions paused and review the
conflicting simulation evidence manually. A mixed response advises a retry only for
the separate temporary failure. Missing kind or invalid retry guidance also leads to
abstention, regardless of score.
Only retry advice carries a delay; all other results carry null. No sleep or retry is executed.

Retry at most once. The caller owns the attempt history: for a response received after that
retry, pass `retry_attempted=True` to `route_http` or `route_mcp`, or use the CLI flag
`--retry-attempted`. Another otherwise valid retry recommendation becomes `abstain` with
reason `retry_budget_exhausted` and a null delay. A completed low, medium or high response
keeps its ordinary action; coverage unknowns and invalid guidance keep their existing reasons.

This command handles a second unknown response without making another request:

```sh
echo '{"risk_level":"unknown","unknown_kind":"infrastructure","next_action":"retry","retry_after_seconds":60}' | python -B examples/assessment_policy.py --transport http --http-status 200 --retry-attempted
```

The Python context is keyword-only and accepts exactly `True` or `False`; other values yield
`abstain` with reason `invalid_retry_context`. Existing transport and envelope errors take
priority. Omitting the context preserves existing behavior, including positional `http_status`.
A `retry_attempted` field inside assessment JSON is ignored: only the caller argument or CLI
flag supplies history. The adapter does not track attempts, store state, or perform retries.

This adapter validates only consumed status, envelope, verdict, unknown-guidance fields and
caller-supplied retry context.
When `expected_chain` is provided, it also requires an evidence object with a valid,
exactly matching `chain_searched` and rejects contradictory pool or network-selection
metadata. The keyword-only context accepts the canonical names
`ethereum`, `bsc`, `base`, `polygon`, `arbitrum`, `optimism`, `avalanche` and `solana`.
Aliases, case changes and other values abstain with `invalid_expected_chain`; missing or
invalid observed context yields `chain_context_unavailable`, and a different supported
chain yields `assessment_chain_mismatch`. These results never carry a retry delay.
The CLI uses the same policy through `--expected-chain base`. Omitting the context (or
passing `None` in Python) preserves existing routing. Existing transport/envelope errors
take priority, and the caller-owned retry budget still applies to matching-chain responses.
An `expected_chain` field in response JSON does not supply caller context.
Use `expected_address` in Python or `--expected-address` on the CLI to bind the
response to the caller's full token address. EVM hex letter case is normalized.
A Solana address must be valid 32-byte base58 and is matched exactly. A missing,
invalid or different response address abstains without a retry.
It does not validate the complete assessment schema: for example, a low response with a malformed
unused score can still continue evaluation. `checked_at` and `evidence_max_age_seconds` remain
response context; an integrator must apply its own pre-registered freshness/workflow policy.
`checked_at` is when the answer was created. `evidence_max_age_seconds` is a request-level
upper bound on local cache residence observed when JSON is returned from cache to request
logic and usable cached bytecode is reused during the request. JSON later rejected or
replaced still counts; this is not the
precise age of only the finally adopted evidence. Positive fractions round up to whole
seconds; negative clock skew counts as zero. Bytecode can have a longer cache TTL than
market responses. Zero means no positive local cache residence was recorded, not that
every upstream observation is live. This is not the age of every market field, an indexer's
observation or a block, and does not prove current executability. For example, a 59-second
cached JSON response identifying the wrong token is rejected and live GeckoTerminal data
supplies the final pool: the field still reports 59, which does not mean the final pool
fields are 59 seconds old. Fresh-cache reuse alone does not imply an outage or lower
confidence; existing `served_stale` disclosures still identify fallback data returned
because an upstream did not answer.
The example neither authenticates the response nor invents a freshness threshold or service goal.

The CLI reads at most one MiB of UTF-8 JSON. Duplicate keys, nonstandard NaN/Infinity literals,
malformed or oversized input and invalid arguments fail with a fixed diagnostic and nonzero exit,
without echoing input or credentials. Parser failures from deeply nested text are handled safely.
A parseable response that leads to abstention exits zero, including an unsupported envelope shape.

> VetAgent reports observable on-chain risk. It does not size positions, does not
> give financial advice, and cannot detect off-chain risk (team behaviour, social
> engineering, or a rug executed through governance). Never present its output as
> a recommendation to buy.

---

## 🌐 HTTP API (also callable without MCP)

```
GET /health
GET /assess/{address}
GET /liquidity/{address}
GET /new-pools?chain=solana&limit=10
```

---

## 📊 Data Sources
| Source | Covers |
|---|---|
| DexScreener + GeckoTerminal (fallback) | Multi-chain meme/new tokens, price, liquidity, pools |
| honeypot.is | Sell-simulation and tax evidence on Ethereum, BSC and Base |
| RugCheck | Solana rug risk score |

The engine uses **source resilience**: if DexScreener is unavailable, GeckoTerminal is used as fallback for liquidity.

---

## 🎯 Example Agent Prompts
- *"Assess token 0x7D1A... for risk and show me every signal that fired."*
- *"Scan the 5 newest Solana pools and flag any with rug risk."*
- *"Check liquidity depth of 0xC02... to estimate slippage risk."*

---

## 🔗 Links
- Live: **https://vetagent.dev**
- GitHub: [github.com/jakegu1/vetagent](https://github.com/jakegu1/vetagent)
