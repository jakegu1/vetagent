"""mcp_server.py — a minimal MCP streamable-http handler.

Hand-rolled rather than built on the official mcp SDK because:
- Cloudflare Python Workers (Pyodide) is a compatibility gamble with heavy SDKs
  (pydantic/uvicorn/httpx)
- we expose exactly 3 tools, so routing JSON-RPC by hand is smaller, faster and steadier
- streamable-http is really just one POST endpoint answering in JSON-RPC 2.0

Lifecycle:
- initialize                 -> protocol version + capabilities + serverInfo
- notifications/initialized  -> a notification: no id, no response
- tools/list                 -> tool list (name/description/inputSchema/outputSchema)
- tools/call                 -> run the tool, return content + structuredContent
- anything else              -> a top-level JSON-RPC error (not stuffed into result)
"""

import contextvars
import json
import math
from contextlib import contextmanager

import risk  # reuse the pure-Python risk engine (risk.py)
import liquidity_comparison

SERVER_VERSION = "0.2.2"
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
# Only the handshake-era revisions above can be negotiated with initialize.
MODERN_PROTOCOL = "2026-07-28"
ALL_PROTOCOLS = (MODERN_PROTOCOL, *SUPPORTED_PROTOCOLS)
PROTOCOL_META = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES_META = "io.modelcontextprotocol/clientCapabilities"

# Standard JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_SIGNAL_SCHEMA = {
    "type": "object",
    "properties": {
        "severity": {"type": "string", "enum": ["ok", "info", "warn", "critical", "fatal"]},
        "name": {"type": "string"},
        "message": {"type": "string"},
        "category": {"type": "string"},
    },
}

_CHECKED_AT = {"type": "string", "description": "When this answer was made, ISO-8601 UTC."}

_DEXSCREENER_MARKET_ID = {
    "type": "string", "minLength": 128, "maxLength": 128, "pattern": liquidity_comparison.MARKET_ID_PATTERN,
    "description": "Full DexScreener Ethereum Curve or Balancer market ID. For market rechecks only.",
}

_MARKET_REF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "description": "Exact market from a previous listing. Only this chain, provider and complete identity can match.",
    "required": ["chain", "source"],
    "oneOf": [
        {"required": ["pool_id"], "not": {"required": ["market_id"]}},
        {"required": ["market_id", "dex"], "not": {"required": ["pool_id"]}},
    ],
    "properties": {
        "chain": {"type": "string"},
        "source": {"enum": ["dexscreener", "coingecko", "geckoterminal"]},
        "pool_id": {"type": "string"},
        "market_id": _DEXSCREENER_MARKET_ID,
        "dex": {"type": "string", "description": "Venue ID, required for a composite market ID."},
    },
}

_COMPARISON_CONTEXT_SCHEMA = {
    "type": "array", "maxItems": 8,
    "description": "Optional client-carried observations, at most 8 and 8192 UTF-8 JSON bytes. "
                   "Pass a prior comparison_context unchanged, or [] to start. These are client "
                   "observations, not signed service records. An identified drained observation "
                   "has a numeric USD estimate of zero. An unpriced Balancer observation can "
                   "identify a market and has a null USD estimate. No server history is stored.",
    "items": {
        "type": "object", "additionalProperties": False,
        "required": [field for field in liquidity_comparison.OBSERVATION_FIELDS if field != "best_pair_address"],
        "oneOf": [{"required": ["best_pair_address"]}, {"required": ["best_pair_market_id"]}],
        "properties": {
            "status": {"type": "string", "enum": ["ok", "drained", "unpriced"]},
            "address": {"type": "string", "maxLength": 66},
            "best_pair_chain": {"type": "string", "enum": list(liquidity_comparison._CHAINS)},
            "best_pair_address": {"type": "string", "maxLength": 66},
            "best_pair_market_id": _DEXSCREENER_MARKET_ID,
            "best_pair_dex": {"const": "balancer"},
            "source": {"type": "string", "enum": list(liquidity_comparison._SOURCES)},
            "checked_at": {"type": "string", "maxLength": 32},
            "liquidity_usd": {"type": ["number", "null"], "minimum": 0},
        },
        "allOf": [
            {"if": {"required": ["best_pair_market_id"]},
             "then": {"properties": {"best_pair_chain": {"const": "ethereum"},
                                     "source": {"const": "dexscreener"}}},
             "else": {"not": {"required": ["best_pair_dex"]}}},
            {"if": {"properties": {"status": {"const": "unpriced"}}},
             "then": {"required": ["best_pair_dex"], "properties": {"liquidity_usd": {"type": "null"}}},
             "else": {"properties": {"liquidity_usd": {"type": "number"}}}},
            {"if": {"properties": {"status": {"const": "drained"}}},
             "then": {"properties": {"liquidity_usd": {"const": 0}}}},
        ],
    },
}

_COMPARISON_SCHEMA = {
    "type": "object",
    "description": "Returned when comparison_context is supplied. Uses the latest strictly "
                   "earlier comparable client observation of this token, chain, complete pool or market ID "
                   "and provider, including the venue for a market ID. USD estimate change is not a reserve flow or executable depth. "
                   "A repeat or unordered market retrieval preserves the prior baseline "
                   "(no_new_market_data). A changed pool_transition and "
                   "baseline_is_latest_observation=false disclose a return to an older pool baseline.",
    "required": ["status", "baseline_origin"],
    "properties": {
        "status": {"type": "string", "enum": ["compared", "not_comparable"]},
        "reason": {"type": "string"},
        "baseline_origin": {"type": "string", "enum": ["client_observation"]},
        "before_checked_at": _CHECKED_AT, "after_checked_at": _CHECKED_AT,
        "before_usd": {"type": "number"}, "after_usd": {"type": "number"},
        "change_usd": {"type": "number"},
        "baseline_is_latest_observation": {"type": "boolean"},
        "context_evicted": {"type": "integer", "minimum": 1},
        "nonprior_observations": {"type": "integer", "minimum": 1,
            "description": "Client observations at or after the current reply time; excluded as baselines."},
        "pool_transition": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["changed", "unchanged", "ambiguous"]},
            "previous_pool_address": {"type": "string"}, "previous_market_id": _DEXSCREENER_MARKET_ID,
            "previous_market_dex": {"const": "balancer"},
            "previous_checked_at": _CHECKED_AT,
        }},
    },
}

_TRADE_ACTIVITY_SCHEMA = {
    "type": "object",
    "description": "Buys plus sells for this pool in the last hour and the five hours "
                   "before it, as of the listing observation. Can be reported for a verified "
                   "market without a USD estimate. Omitted when the provider's counts are missing or inconsistent.",
    "properties": {
        "trades_last_1h": {"type": "integer", "minimum": 0},
        "trades_prior_5h": {"type": "integer", "minimum": 0},
    },
    "required": ["trades_last_1h", "trades_prior_5h"],
}

_TARGET_TOKEN_TRADES_SCHEMA = {
    "type": "object",
    "description": "Provider-reported buys and sells of the requested token in this market, "
                   "in the last hour and preceding five hours at the source observation. "
                   "Reported trades cannot verify a sale from a particular wallet.",
    "properties": {
        "buys_last_1h": {"type": "integer", "minimum": 0},
        "sells_last_1h": {"type": "integer", "minimum": 0},
        "buys_prior_5h": {"type": "integer", "minimum": 0},
        "sells_prior_5h": {"type": "integer", "minimum": 0},
    },
    "required": ["buys_last_1h", "sells_last_1h", "buys_prior_5h", "sells_prior_5h"],
}

_COMPARISON_MARKET_SCHEMA = {
    "type": "object",
    "required": ["role", "price_usd", "liquidity_usd", "market_retrieved_at"],
    "oneOf": [{"required": ["pool_id"]}, {"required": ["market_id"]}],
    "properties": {
        "role": {"enum": ["current", "other"]},
        "pool_id": {"type": "string", "description": "Complete validated pool ID."},
        "market_id": {**_DEXSCREENER_MARKET_ID,
                      "description": "Full DexScreener Ethereum Curve or Balancer market reference."},
        "dex": {"type": "string", "description": "The reported trading venue, when known."},
        "paired_asset": {"type": "object", "required": ["address"], "properties": {
            "address": {"type": "string"}, "symbol": {"type": "string"},
        }},
        "price_usd": {"type": ["number", "null"], "description": "USD price for the queried token."},
        "liquidity_usd": {"type": "number", "exclusiveMinimum": 0,
                          "description": "Accepted USD estimate, rounded to six significant digits."},
        "liquidity_reserve_check": {"const": "not_checkable"},
        "trade_activity": _TRADE_ACTIVITY_SCHEMA,
        "target_token_trades": _TARGET_TOKEN_TRADES_SCHEMA,
        "market_retrieved_at": {"type": ["string", "null"],
                                "description": "VetAgent retrieval time for this row's own listing."},
        "served_stale": {"const": True, "description": "This row came from stale cached fallback."},
    },
}

_MARKET_COMPARISON_SCHEMA = {
    "type": "object",
    "description": "Positive estimates from the liquidity reply's returned chain and provider, "
                   "within its fetched listings. Markets are separate observations and cannot be added as sell depth.",
    "required": ["status"],
    "properties": {
        "status": {"enum": ["available", "unavailable"]},
        "reason": {"enum": ["no_usable_market", "current_identity_unconfirmed", "direct_pool_lookup"]},
        "chain": {"type": "string"},
        "source": {"type": "string"},
        "eligible_other_markets": {"type": "integer", "minimum": 0},
        "shown_other_markets": {"type": "integer", "minimum": 0, "maximum": 2},
        "markets": {
            "type": "array", "minItems": 1, "maxItems": 3,
            "items": _COMPARISON_MARKET_SCHEMA,
        },
    },
}

_MARKET_ALTERNATIVES_SCHEMA = {
    "type": "object",
    "description": "Eligible alternatives from a complete lookup of the requested source. "
                   "The requested market remains unobserved and no alternative is selected.",
    "required": ["status", "chain", "source", "eligible_markets", "shown_markets", "markets"],
    "properties": {
        "status": {"const": "available"},
        "chain": {"type": "string"},
        "source": {"type": "string"},
        "eligible_markets": {"type": "integer", "minimum": 0},
        "shown_markets": {"type": "integer", "minimum": 0, "maximum": 2},
        "markets": {
            "type": "array", "maxItems": 2,
            "items": {
                **_COMPARISON_MARKET_SCHEMA,
                "properties": {**_COMPARISON_MARKET_SCHEMA["properties"], "role": {"const": "other"}},
            },
        },
    },
}

_OWNER_POWERS_SCHEMA = {
    "type": "object",
    "description": "Optional, incomplete bytecode observations; not a current-permission audit.",
    "properties": {
        "evidence_basis": {
            "type": "string", "enum": ["bytecode_selector_match"],
            "description": "Matched selectors are code indicators, not verified callable actions "
                           "or evidence of present control.",
        },
        "matched_selectors": {
            "type": "object",
            "description": "Existing capability labels mapped to the unique lowercase "
                           "eight-hex selectors matched in the observed bytecode.",
            "additionalProperties": {
                "type": "array", "uniqueItems": True,
                "items": {"type": "string", "pattern": "^[0-9a-f]{8}$", "maxLength": 8},
            },
        },
        "current_authority": {
            "type": "string", "enum": ["not_checked"],
            "description": "Authority, activation and reachability were not observed.",
        },
        "powers": {
            "type": "array", "items": {"type": "string"},
            "description": "Legacy capability labels for code indicators, not verified "
                           "actions or current control.",
        },
        "found_none": {
            "type": "boolean",
            "description": "True means this incomplete scan found no mapped selector. "
                           "It does not prove absence of permissions.",
        },
        "scan_is_incomplete": {
            "type": "boolean", "description": "The bytecode scan does not cover every permission mechanism.",
        },
        "is_proxy": {
            "type": "boolean",
            "description": "Proxy-wrapper indicator; wrapper observations do not establish "
                           "implementation permissions.",
        },
        "selectors_dispatched": {
            "type": "integer", "minimum": 0,
            "description": "Number of dispatch selectors recognized by the incomplete scan.",
        },
        "bytecode_bytes": {"type": "integer", "minimum": 0, "description": "Size of the observed bytecode."},
        "unavailable": {
            "type": "string",
            "description": "Reason for a failed or unusable bytecode observation, not a completed no-match scan.",
        },
    },
}

_POOL_SCOPE_DETAILS_SCHEMA = {
    "type": "object",
    "description": "Verbose-only correspondence facts for the final displayed market and adopted "
                   "simulator response. The market and reported IDs are complete when available.",
    "properties": {
        "reason": {"type": ["string", "null"],
                   "enum": [None, "chain_conflict", "pool_conflict", "invalid_response", "no_market",
                            "no_simulation", "invalid_pool", "missing_pool", "missing_chain"],
                   "description": "Why correspondence is unknown; null for same or different."},
        "market_pool": {"type": ["string", "null"], "maxLength": 66,
                        "description": "Complete validated pool ID of the final displayed market."},
        "market_chain": {"type": ["string", "null"], "description": "Known chain of the final displayed market."},
        "adopted_response": {"type": "string", "enum": ["default", "retry", "none"],
                             "description": "Which simulator response the existing engine retained."},
        "policy_chain": {"type": ["string", "null"],
                         "description": "Existing engine validation/coverage context, not an observed chain."},
        "requested_chain": {"type": ["string", "null"],
                            "description": "Chain actually encoded in the simulator request, not a source observation."},
        "requested_pool": {"type": ["string", "null"],
                           "description": "Explicit pool request for the adopted response; never fills a missing report."},
        "reported_chain": {"type": ["string", "null"],
                           "description": "Known, consistent chain declared by the adopted response; null when unknown."},
        "reported_pool": {"type": ["string", "null"],
                          "description": "Valid, consistent 20-byte EVM venue declared by the adopted response."},
        "retry": {"type": "object", "description": "Only present when a pool-scoped retry occurred.",
                  "properties": {
                      "requested_pool": {"type": ["string", "null"]},
                      "reported_chain": {"type": ["string", "null"]},
                      "reported_pool": {"type": ["string", "null"]},
                      "accepted": {"type": "boolean", "description": "Whether the retry replaced the default response."},
                  }},
    },
}

_REFERENCE_COMPARISON_SCHEMA = {
    "type": "object", "required": ["relation", "pool_id"],
    "properties": {
        "relation": {"type": "string", "enum": ["same", "different", "unknown"]},
        "pool_id": {"type": ["string", "null"], "maxLength": 66,
                    "description": "Full observed ID on the reference network, or null for unknown."},
    },
    "if": {"properties": {"relation": {"const": "unknown"}}},
    "then": {"properties": {"pool_id": {"type": "null"}}},
    "else": {"properties": {"pool_id": {"type": "string"}}},
}

_REFERENCE_POOL_SCHEMA = {
    "type": "object", "required": ["chain", "pool_id", "assessment_market", "simulator"],
    "description": "Only with reference_pool_id. Compare the final displayed market and the adopted "
                   "simulator's reported venue independently to the caller's pool. Simulator comparisons "
                   "require 20-byte IDs on Ethereum, Base or BSC. A match establishes identity only.",
    "properties": {
        "chain": {"type": "string", "enum": list(liquidity_comparison._CHAINS)},
        "pool_id": {"type": "string", "maxLength": 66, "description": "The caller's reference ID."},
        "assessment_market": _REFERENCE_COMPARISON_SCHEMA,
        "simulator": _REFERENCE_COMPARISON_SCHEMA,
    },
}

_NETWORK_SELECTION_SCHEMA = {
    "type": "object",
    "description": "Requested network, observed market scope and outcome of the extra DexScreener lookup. "
                   "An empty listing differs from an unconfirmed lookup.",
    "required": ["requested_chain", "status", "lookup"],
    "properties": {
        "requested_chain": {"type": "string", "enum": list(liquidity_comparison._CHAINS)},
        "returned_chain": {"type": "string"},
        "status": {"type": "string", "enum": ["matched", "different", "unresolved"]},
        "lookup": {"type": "string", "enum": ["found", "empty", "unconfirmed", "incompatible_address"]},
    },
}

_ASSESS_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "address": {"type": "string"},
        "risk_level": {
            "type": "string",
            "enum": ["low", "medium", "high", "unknown"],
            "description": ("'unknown' means a critical check could not be completed. "
                            "It is NOT a low-risk result and must not justify a trade."),
        },
        "risk_score": {"type": "integer", "description": "0-100; higher is more dangerous"},
        "confidence": {
            "type": "string", "enum": ["low", "medium", "high"],
            "description": "How complete the input data was — not how safe the token is.",
        },
        "signals": {"type": "array", "items": _SIGNAL_SCHEMA},
        "recommendation": {"type": "string"},
        "network_selection": _NETWORK_SELECTION_SCHEMA,
        "evidence": {"type": "object", "properties": {
            "chain_searched": {"type": "string", "description": "Assessment search scope. "
                               "It can come from the request hint when no market was observed."},
            "best_pair": {"type": "object", "properties": {
                "pool_id": {"type": "string", "maxLength": 66,
                            "description": "Complete validated ID of the final displayed market, "
                                           "including an identified single-pool provider zero. "
                                           "Available in compact and verbose replies. EVM IDs are "
                                           "20 or 32 bytes; Solana IDs decode to 32 bytes and retain case."},
            }},
            "token2022": {"type": "object", "properties": {
                "transfer_fee_bps": {
                    "type": "array", "minItems": 2, "maxItems": 2,
                    "items": {"type": ["integer", "null"], "minimum": 0, "maximum": 10000},
                    "description": "Reported Token-2022 rates in basis points, older then newer. "
                                   "Null means unreadable. The active period is not established.",
                },
                "transfer_fee_max_raw_exact": {
                    "type": "array", "minItems": 2, "maxItems": 2,
                    "items": {"type": ["string", "null"], "pattern": "^(0|[1-9][0-9]{0,19})$"},
                    "description": "Exact u64 caps in smallest token units, older then newer, as "
                                   "decimal strings. Null means unreadable. Prefer these strings "
                                   "in clients that cannot represent all u64 values as numbers.",
                },
                "transfer_fee_max_raw": {
                    "type": "array", "minItems": 2, "maxItems": 2,
                    "items": {"type": "integer", "minimum": 0},
                    "description": "Legacy numeric caps, older then newer, present only when both are readable.",
                },
            }},
            "owner_powers": _OWNER_POWERS_SCHEMA,
            "pool_link": {"type": "string", "enum": ["same", "different", "unknown"],
                           "description": "Correspondence between the final displayed market and the "
                                          "source-reported venue of the adopted simulator response. "
                                          "same/different compare those identities; unknown means the comparison "
                                          "could not be established. The discovered or alerted pool is not compared. "
                                          "Even same does not establish simulation success, safety, or "
                                          "wallet/amount-specific executability."},
            "sell_evidence_conflict": {"type": "boolean", "const": True,
                                       "description": "Sell evidence conflicts internally or with the assessed token "
                                                      "or network. Review manually."},
            "pool_link_details": _POOL_SCOPE_DETAILS_SCHEMA,
            "reference_pool": _REFERENCE_POOL_SCHEMA,
            "max_sell": {
                "type": "object",
                "description": "Optional per-sell cap reported by the adopted successful Honeypot.is simulation. "
                               "Amount is an exact nonnegative uint256 decimal string in smallest units of the "
                               "assessed token, not the paired asset. A displayed market is required. "
                               "Missing does not mean unlimited. "
                               "pool_link qualifies correspondence to the displayed market; different/unknown "
                               "does not establish its cap. This is not a wallet-specific execution guarantee.",
                "required": ["source", "scope", "amount", "unit", "pool_link"],
                "properties": {
                    "source": {"type": "string", "enum": ["honeypot.is"]},
                    "scope": {"type": "string", "enum": ["simulated_transaction"]},
                    "amount": {"type": "string", "maxLength": 78},
                    "unit": {"type": "string", "enum": ["token_smallest_unit"]},
                    "pool_link": {"type": "string", "enum": ["same", "different", "unknown"]},
                },
            },
        }},
        "driver": {"type": ["object", "null"],
                   "description": "The signal that decided the verdict: {name, category}. "
                                  "null when nothing above ok fired."},
        "checked_at": _CHECKED_AT,
        "evidence_max_age_seconds": {
            "type": "integer",
            "description": "Request-level upper bound on local cache residence observed when JSON is "
                           "returned from cache and usable cached bytecode is reused during the request. "
                           "JSON later rejected or replaced still "
                           "counts; this is not the precise age of only the finally adopted evidence. "
                           "Positive fractions round up to whole seconds; negative clock skew counts "
                           "as zero. Bytecode may use a longer cache TTL. "
                           "Zero means no positive local cache residence was recorded; it does not "
                           "prove that upstream observations are live or currently executable."},
        "unknown_kind": {"type": "string", "enum": ["infrastructure", "coverage", "mixed"],
                         "description": "Present only when risk_level is unknown."},
        "next_action": {"type": "string", "enum": ["retry", "abstain"]},
        "retry_after_seconds": {"type": "integer"},
    },
    "required": ["address", "risk_level", "risk_score", "confidence", "signals"],
}

_RAW_UINT = {"type": "string", "pattern": "^(0|[1-9][0-9]{0,77})$"}
_KNOWN_BALANCE_ITEM = {
    "type": "object", "required": ["status"],
    "properties": {
        "status": {"type": "string", "enum": ["ok", "unavailable"]},
        "address": {"type": "string", "pattern": "^0x[0-9a-fA-F]{40}$"},
        "balance_raw": _RAW_UINT,
        "supply_percent": {"type": "string", "description": "Percent of total supply. Six decimals, or "
                           "'<0.000001' for a smaller positive share."},
        "reason": {"type": "string"},
    },
}
_KNOWN_ADDRESS_BALANCES = {
    "type": "object", "required": ["status", "address", "chain", "source", "pool_id"],
    "properties": {
        "status": {"type": "string", "enum": ["ok", "partial", "unavailable"]},
        "reason": {"type": "string", "description": "Why the fixed-block observation is unavailable."},
        "message": {"type": "string", "description": "Manual recheck guidance when rpc_rate_limited reports "
                    "an HTTP 429 on the node's chain ID read."},
        "address": {"type": "string"},
        "chain": {"type": ["string", "null"]},
        "source": {"type": "string", "enum": ["public_rpc"]},
        "pool_id": {"type": ["string", "null"]},
        "block_number": _RAW_UINT,
        "block_hash": {"type": "string", "pattern": "^0x[0-9a-f]{64}$"},
        "total_supply_raw": _RAW_UINT,
        "balances": {"type": "object", "required": ["pool", "zero", "dead"],
                     "properties": dict.fromkeys(("pool", "zero", "dead"), _KNOWN_BALANCE_ITEM)},
    },
}

TOOLS = [
    {
        "name": "assess_token_risk",
        "title": "Assess Token Risk",
        "description": (
            "Safety check to run BEFORE buying, holding, or recommending a token. "
            "Returns an actionable verdict (low / medium / high / unknown), a 0-100 risk "
            "score, and the individual signals behind it.\n"
            "Covers on every chain: liquidity depth, trading-pair age, cross-chain "
            "presence, same-ticker impersonation.\n"
            "Covers on Ethereum, BSC and Base only: sell simulation (honeypot detection, "
            "buy/sell/transfer taxes), whether the contract is open source, and the "
            "aggregate verdicts of upstream security scanners.\n"
            "Covers on Solana: the mint/freeze authority, the RugCheck score, and the "
            "SPL Token-2022 extension block -- non-transferable, frozen-by-default, "
            "transfer fee (with its cap), permanent delegate, transfer hook, pausable, "
            "close authority, scaled balances and interest-bearing balances. Every "
            "other extension the report carries is named in the answer with the reason "
            "it is not scored, so silence about one means it was considered, not that "
            "it went unread.\n"
            "A compatible chain_hint is a network preference. If the initial market listing "
            "contains only other networks, VetAgent checks the preferred network first. "
            "When a different market is used, network_selection and the recommendation "
            "identify the scope of the rating. That rating does not cover the requested network. "
            "Set require_requested_network=true with a supported chain_hint to receive a tool error "
            "when that network cannot be confirmed.\n"
            "No sell simulation runs on Solana, nor on the four other EVM chains accepted "
            "as a chain_hint (polygon, arbitrum, optimism, avalanche): nothing there tests "
            "whether a holder can sell, so the answer comes back 'unknown' rather than "
            "'low'. "
            "On Solana, holder concentration is reported only when RugCheck supplies a holder list; missing lists remain a coverage gap. "
            "Identified liquidity-pool accounts are excluded when matching identities are available; "
            "otherwise the reported share may include pools. This check is unavailable on EVM.\n"
            "IMPORTANT: risk_level 'unknown' means a critical check could not be completed. "
            "It is NOT a low-risk result and must not be used to justify a trade. "
            "Read unknown_kind and evidence.data_gaps for each missing or contradictory check. "
            "An 'infrastructure' unknown advises 'retry' once after retry_after_seconds. "
            "A 'coverage' unknown uses 'abstain'. A 'mixed' unknown advises 'retry' only for its temporary upstream failure. "
            "If evidence.sell_evidence_conflict is true, pause automated actions and review the conflict manually. "
            "A retry can retrieve missing evidence. "
            "'confidence' measures how "
            "complete the input data was, not how safe the token is.\n"
            "evidence.pool_link compares the final displayed market with the source-reported "
            "pool of the adopted simulator response. same/different describe those identities; "
            "unknown means the comparison could not be established. This does not compare a "
            "discovered or alerted pool, and same does not establish a successful simulation.\n"
            "For a separate comparison to your pool, supply reference_pool_id in strict network mode. "
            "evidence.reference_pool compares each venue independently. It does not select a pool, "
            "verify token membership, or show that a sale succeeded.\n"
            "Reports observable on-chain risk only. Not financial advice, does not size "
            "positions, and cannot see off-chain risk such as team behaviour, social "
            "engineering, or a rug executed through governance. Treat 'low' as 'no fatal "
            "signal found in the checks that ran', never as 'safe to buy'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "address": {
                    "type": "string",
                    "pattern": r"^\s*(0x[0-9a-fA-F]{40}|[1-9A-HJ-NP-Za-km-z]{32,44})(\?[\s\S]*|\s*)$",
                    "description": "Pass address in flat SDK arguments. Use a verified EVM token contract "
                                   "(0x + 40 hex digits) or case-sensitive Solana mint (32-44 base58 characters). "
                                   "Shape alone cannot verify a token. From discovery, pass assessment_args "
                                   "unchanged as the entire arguments object without a wrapper, row or "
                                   "token_address alias. If absent, ask. Never guess an address or chain.",
                },
                "chain_hint": {"type": "string",
                               "description": "Optional chain name (ethereum / bsc / base / polygon / "
                                              "arbitrum / solana). Strongly recommended: Ethereum forks "
                                              "such as PulseChain inherit contract addresses, so the same "
                                              "address exists on several chains at wildly different prices. "
                                              "Without it, an answer covers one chain -- the one holding "
                                              "the most depth -- and names it."},
                "verbose": {"type": "boolean", "default": False,
                            "description": "Return full upstream evidence. Off by default to save tokens."},
                "require_requested_network": {"type": "boolean", "default": False,
                                              "description": "Require verified evidence for chain_hint."},
                "reference_pool_id": {
                    "type": "string", "minLength": 32, "maxLength": 66,
                    "pattern": "^(0x([0-9a-fA-F]{40}|[0-9a-fA-F]{64})|[1-9A-HJ-NP-Za-km-z]{32,44})$",
                    "description": "Compare a complete pool ID with require_requested_network=true and "
                                   "a supported chain_hint. EVM IDs are 20 or 32 bytes. Solana IDs must "
                                   "decode to 32 bytes and preserve case. No simulator venue is requested.",
                },
            },
            "required": ["address"],
            "if": {"required": ["reference_pool_id"]},
            "then": {"required": ["chain_hint", "require_requested_network"],
                     "properties": {"require_requested_network": {"const": True}}},
        },
        "outputSchema": _ASSESS_OUTPUT_SCHEMA,
        "annotations": {"readOnlyHint": True, "openWorldHint": True,
                        "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "get_token_liquidity",
        "title": "Get Token Liquidity",
        "description": (
            "Liquidity snapshot for a token's primary trading pair: price, 24h volume, "
            "pair count and the chains it trades on. Optional trade_activity reports buys plus sells "
            "in the last hour and the preceding five hours from that selected pool's raw integer counts. "
            "Optional target_token_trades splits each window into buys and sells of the requested token "
            "when the market and token sides can be verified. Reported trades cannot verify your own sale. "
            "Missing counts are omitted; observed zeros remain zero.\n"
            "Set include_other_markets to true to show the current market and up to two more "
            "qualified markets from the same provider and returned network, with no additional upstream request. "
            "Eligible counts refer to the fetched listings. Missing identities or estimates may make comparison unavailable.\n"
            "To recheck a particular market, pass market_ref with its chain, source and complete ID. "
            "Only the requested provider's listing can confirm it. An unavailable selection carries a reason.\n"
            "Alternatively paste a full HTTPS DEX Screener pool link as address to read the linked pool directly. "
            "pool_link_context names both tokens; address, price and directional trades describe the base token. "
            "Other markets are outside this single-pool lookup. After a confirmed DEX Screener rate limit, "
            "a coingecko_retry_pool_id can be used with an explicit CoinGecko market_ref to check that "
            "complete linked address. Lower-case Solana page aliases require a previously verified identity.\n"
            "Set include_known_address_balances to true to read the selected pool and canonical "
            "zero/dead addresses at one verified block on Ethereum, BSC or Base. Percentages use "
            "the token's totalSupply at that block. Partial results identify missing reads. "
            "These are token balances, without attribution to an owner, lock or burn.\n"
            "chain_hint is a network preference. If only other networks appear in the initial "
            "listing, VetAgent checks the requested network before returning another market. "
            "When present, network_selection explains the requested lookup and returned scope. "
            "A market from another network is reported separately from any requested-network change.\n"
            "For native change estimates, pass the previous comparison_context unchanged "
            "(or [] to start). The server selects the latest comparable client observation with "
            "the same token, chain, complete pool or market ID and provider, and separately discloses "
            "a change from the most recent selected pool. It never subtracts different pools or "
            "providers, and refuses stale fallback. Context is bounded client observation, not "
            "signed service history. No server history is stored. Legacy calls remain snapshots. "
            "The local examples/liquidity_compare.py CLI remains available for saved replies. "
            "Qualified Ethereum Curve and Balancer markets may use best_pair_market_id in place of "
            "best_pair_address. Carry the entire DexScreener ID for rechecks and never use "
            "its components to address a contract or run a simulation. Keep best_pair_dex "
            "in Balancer observations. They may identify a market with no USD estimate, "
            "without replacing an earlier numeric baseline. "
            "checked_at is reply time. market_retrieved_at is when VetAgent obtained the "
            "selected estimate and may precede the reply for cached data. If no newer market "
            "retrieval is confirmed, the comparison returns no_new_market_data and keeps the baseline.\n"
            "Check 'status' before using the numbers. 'ok' means usable upstream data, "
            "not independently verified reserves or executable sell depth. "
            "The optional liquidity_reserve_check marker says 'not_checkable' when a "
            "positive selected estimate has no computable reserve cap. A missing marker "
            "never asserts that reserves, prices or an exit trade were independently verified. "
            "'unavailable' means the upstream request failed, which does NOT mean the "
            "token has no liquidity. 'not_found' means no trading pair exists for this "
            "address at all. 'unpriced' means pairs exist but no usable USD estimate is available, "
            "so liquidity_usd is null and the depth is unknown -- this is NOT a report of "
            "zero liquidity. 'drained' means the USD liquidity estimates for the returned market "
            "scope are zero, including estimates capped by reserve evidence. A drained result "
            "with a complete pool ID, chain and provider can participate in a same-pool recheck. "
            "This identity is included only for a single pool whose provider reported zero."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "address": {"type": "string", "description": "Token contract address or full HTTPS DEX Screener pool link."},
                "chain_hint": {"type": "string",
                               "description": "Optional network preference; inspect network_selection if returned."},
                "comparison_context": _COMPARISON_CONTEXT_SCHEMA,
                "include_other_markets": {"type": "boolean", "default": False,
                                          "description": "Include up to two other markets from this lookup."},
                "market_ref": _MARKET_REF_SCHEMA,
                "include_known_address_balances": {"type": "boolean", "default": False,
                                                   "description": "Opt in to a fixed-block public node read."},
            },
            "required": ["address"],
        },
        "outputSchema": {
            "type": "object",
            "properties": {
                "address": {"type": "string"},
                "status": {"type": "string",
                           "enum": ["ok", "not_found", "unpriced", "drained",
                                    "unavailable"]},
                "price_usd": {"type": ["number", "null"]},
                "source": {"type": "string", "description": "Liquidity data provider, not the trading venue."},
                "best_pair_chain": {"type": "string"},
                "best_pair_dex": {"type": "string", "description": "Selected market's trading venue."},
                "network_selection": _NETWORK_SELECTION_SCHEMA,
                "best_pair_address": {
                    "type": "string",
                    "description": "Optional complete validated selected-pool ID on ok results: "
                                   "20-byte/32-byte EVM hex or 32-byte Solana base58, preserving case. "
                                   "Also included on an identified single-pool drained result or matched market without a USD estimate. "
                                   "Omitted for invalid or conflicting identity. Old truncated display IDs "
                                   "cannot establish exact cross-response identity. No sell simulation runs."},
                "best_pair_market_id": _DEXSCREENER_MARKET_ID,
                "trade_activity": _TRADE_ACTIVITY_SCHEMA,
                "target_token_trades": _TARGET_TOKEN_TRADES_SCHEMA,
                "pool_link_context": {
                    "type": "object", "description": "Verified base and quote token identities for a pasted pool link.",
                    "required": ["base_address", "quote_address", "base_symbol", "quote_symbol", "target_side"],
                    "properties": {"base_address": {"type": "string"}, "quote_address": {"type": "string"},
                                   "base_symbol": {"type": "string"}, "quote_symbol": {"type": "string"},
                                   "target_side": {"enum": ["base"]}},
                },
                "market_comparison": _MARKET_COMPARISON_SCHEMA,
                "market_alternatives": _MARKET_ALTERNATIVES_SCHEMA,
                "market_selection": {
                    "type": "object", "required": ["status", "requested"],
                    "properties": {
                        "status": {"enum": ["matched", "unavailable"]},
                        "requested": _MARKET_REF_SCHEMA,
                        "reason": {"enum": ["market_not_observed", "source_unavailable",
                                            "source_changed", "identity_unconfirmed"]},
                        "upstream_http_status": {"const": 429,
                            "description": "The DEX Screener pool-link request received HTTP 429."},
                        "coingecko_retry_pool_id": {"type": "string",
                            "description": "An exact linked pool address eligible for an explicit CoinGecko lookup."},
                    },
                },
                "known_address_balances": _KNOWN_ADDRESS_BALANCES,
                "comparison_context": _COMPARISON_CONTEXT_SCHEMA,
                "comparison": _COMPARISON_SCHEMA,
                "liquidity_usd": {"type": ["number", "null"]},
                "unpriced_reason": {
                    "type": "string", "enum": ["no_independently_priced_reserve"],
                    "description": "The requested market matched. The provider reported a USD estimate, "
                                   "but VetAgent cannot price either reserve asset independently."},
                "liquidity_reserve_check": {
                    "type": "string", "enum": ["not_checkable"],
                    "description": "The positive upstream estimate was retained, but its "
                                   "reserve amounts could not be checked. Absence of this "
                                   "marker makes no verification claim."},
                "volume_24h_usd": {"type": ["number", "null"]},
                "pairs_total": {"type": "integer"},
                "checked_at": {"type": "string",
                               "description": "Reply time in ISO-8601 UTC, not the source observation time. "
                                              "Source data may be cached."},
                "market_retrieved_at": {"type": ["string", "null"],
                                        "description": "When VetAgent obtained the selected market estimate, "
                                                       "including cache hits. This is not exchange trade time. "
                                                       "Null means the retrieval time could not be verified."},
                "served_stale": {
                    "type": "array",
                    "description": "Present only when an upstream was unreachable and "
                                   "this answer used cached data. Each entry names the "
                                   "source and how many seconds old it was.",
                    "items": {"type": "object"}},
                "chains": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["address", "status"],
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True,
                        "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "find_new_hot_pools",
        "title": "Find New Hot Pools",
        "description": (
            "Scan a chain for the newest and most active trading pools, returning name, "
            "token_address, price, liquidity, 24h volume and pool age.\n"
            "For active-pool queries, use listing=trending to select only the original trending "
            "listing before the limit. The default mixed view puts new pools first. Inspect "
            "pool_age_days, current liquidity and volume; trending, age and one liquidity "
            "observation do not establish sustained funding, exit availability or safety. "
            "Optional USD minimums and activity in both windows filter observed rows before the limit.\n"
            "Discovery only. New pools carry inherently high risk and appearing here is NOT "
            "a safety endorsement. Pass assessment_args unchanged to assess_token_risk when "
            "present; when absent, do not guess an address or chain. This preserves a chain "
            "preference, not a strict chain lock: the engine may report another observed chain. "
            "Before using the result for this target, require evidence.chain_searched to match "
            "assessment_args.chain_hint. Assessment may select a different primary pool. It does not certify "
            "the exact discovered pool or authorize a trade. evidence.pool_link compares the final "
            "displayed market with the source-reported pool of the adopted simulator response, "
            "not the discovered or alerted pool. same does not prove that the discovered pool "
            "was simulated or that any simulation succeeded. For a liquidity observation of the exact "
            "discovered pool, pass liquidity_args unchanged to get_token_liquidity when present."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "chain": {"type": "string", "default": "solana",
                          "description": "Chain name, e.g. solana / ethereum / base / bsc"},
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50},
                "listing": {"type": "string", "enum": ["mixed", "trending"], "default": "mixed",
                            "description": "mixed scans new then trending; trending scans only that listing."},
                "min_liquidity_usd": {"type": "number", "minimum": 0,
                                      "description": "Minimum observed USD liquidity, inclusive."},
                "min_volume_24h_usd": {"type": "number", "minimum": 0,
                                       "description": "Minimum observed 24-hour USD volume, inclusive."},
                "require_activity_both_windows": {"type": "boolean", "default": False,
                                                  "description": "Require trades in the last hour and preceding five hours."},
            },
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True,
                        "destructiveHint": False, "idempotentHint": False},
        "outputSchema": {
            "type": "object",
            "description":
                "Discovery only, never an endorsement. Use assessment_args when present to "
                "preserve the discovered chain preference; do not guess when it is absent. "
                "Require returned evidence.chain_searched to match its chain_hint before using the result.",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["ok", "partial"],
                    "description":
                        "Completeness only, in the default mixed view: ok means both listings were observed; "
                        "partial means only one usable listing was observed. This is "
                        "not a token risk verdict or a safety endorsement. With listing=trending, "
                        "ok means the selected listing was observed, including an empty list; new is not requested.",
                },
                "listing": {"type": "string", "enum": ["trending"],
                            "description": "Present only for the explicitly selected trending scope; absent for mixed."},
                "chain": {"type": "string"},
                "network": {"type": "string",
                            "description": "The upstream's own name for the chain, "
                                           "which differs from `chain` (eth vs ethereum)."},
                "count": {
                    "type": "integer",
                    "description":
                        "How many pools are in `pools`. NOT how many were examined -- "
                        "that is `scanned`. This field reported the fetched total beside "
                        "a shorter list until 2026-09-08, so a caller reading it believed "
                        "it had seen twenty pools when it had three.",
                },
                "scanned": {
                    "type": "integer",
                    "description":
                        "How many distinct pools were examined before the limit was "
                        "applied. Always >= count.",
                },
                "matched_count": {"type": "integer", "minimum": 0,
                                  "description": "Observed pools meeting the supplied filters before the limit."},
                "sources_ok": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["new", "trending"]},
                    "description":
                        "Which of the two upstream listings answered. Both means a full "
                        "mixed scan. In trending mode only the selected trending listing is requested.",
                },
                "sources_failed": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["new", "trending"]},
                    "description":
                        "Which requested listings did NOT answer. Unrequested listings are not failures. "
                        "A non-empty array means this is a "
                        "PARTIAL scan: a smaller `scanned` here is a coverage gap, not a "
                        "quiet market. Treat it as missing information, not as absence.",
                },
                "checked_at": _CHECKED_AT,
                "served_stale": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description":
                        "Present only when an upstream was unreachable and cached data "
                        "was used. Each entry names the source and its age in seconds.",
                },
                "pools": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "pool_id": {
                                "type": "string",
                                "description": "Valid 20-byte/32-byte EVM or Solana base58 pool IDs remain "
                                               "complete, preserving case and any matching network prefix. "
                                               "Other values retain escaped display text capped at 64 input "
                                               "characters plus an ellipsis; they are not complete identities. "
                                               "This identifies the discovered pool, not the assessment's "
                                               "selected market or simulator venue.",
                            },
                            "name": {"type": "string"},
                            "token_address": {
                                "type": "string",
                                "description":
                                    "The base token. Use assessment_args for the chain preference, then "
                                    "verify the returned chain; pool_id is not a token address.",
                            },
                            "assessment_args": {
                                "type": "object",
                                "description": "Arguments preserving the selected chain preference, not a strict lock. "
                                               "Omitted for invalid or wrong-family addresses or unsupported networks. "
                                               "Check returned evidence.chain_searched against chain_hint before use.",
                                "properties": {"address": {"type": "string"}, "chain_hint": {"type": "string"}},
                                "required": ["address", "chain_hint"],
                                "additionalProperties": False,
                            },
                            "liquidity_args": {
                                "type": "object",
                                "description": "Pass unchanged to get_token_liquidity to recheck the discovered pool "
                                               "with the same provider. Omitted without a consistent pool and token identity.",
                                "properties": {
                                    "address": {"type": "string"}, "chain_hint": {"type": "string"},
                                    "market_ref": _MARKET_REF_SCHEMA,
                                },
                                "required": ["address", "chain_hint", "market_ref"],
                                "additionalProperties": False,
                            },
                            "kind": {"type": "string", "enum": ["new", "trending"]},
                            "price_usd": {"type": ["number", "null"]},
                            "liquidity_usd": {"type": ["number", "null"],
                                              "description": "USD liquidity estimate from the provider's listing. "
                                                             "A recheck of this pool may return unpriced."},
                            "volume_24h_usd": {"type": ["number", "null"]},
                            "trade_activity": _TRADE_ACTIVITY_SCHEMA,
                            "pool_age_days": {"type": ["integer", "null"]},
                        },
                        "required": ["pool_id", "name", "token_address", "kind"],
                    },
                },
            },
            "required": ["status", "chain", "network", "count", "scanned",
                         "sources_ok", "sources_failed", "pools"],
        },
    },
]


def _as_bool(v):
    """JSON-RPC clients send booleans as booleans, strings, and 0/1. Read all three.

    bool("false") is True, so a client that sent the string "false" -- which several
    MCP clients do, because the schema type gets lost on the way through -- turned
    verbose on and got the full evidence payload it had explicitly declined.
    """
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _ok(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


class _CallFailure(dict):
    """The private slot belongs to this reply only. JSON sees just the original mapping."""

    __slots__ = ("reason",)

    def __init__(self, reply, reason):
        super().__init__(reply)
        self.reason = reason


def _tool_failure(name, reply, reason):
    return _CallFailure(reply, reason) if name == "assess_token_risk" else reply


# What the client called itself on initialize, for this request only. A contextvar
# rather than a global: a Worker isolate serves many requests and a module-level
# variable would leak one caller's identity into another's telemetry.
_LAST_CLIENT_INFO = contextvars.ContextVar("vetagent_client_info", default="")


def declared_client():
    """The client's own declared name/version, or "" if it never said."""
    try:
        return _LAST_CLIENT_INFO.get()
    except LookupError:
        return ""


@contextmanager
def request_context():
    """A handshake declaration belongs only to the HTTP request that carried it."""
    token = _LAST_CLIENT_INFO.set("")
    try:
        yield
    finally:
        _LAST_CLIENT_INFO.reset(token)


def _server_profile(version):
    server_info = {"name": "vetagent", "version": SERVER_VERSION}
    if version in (PROTOCOL_VERSION, MODERN_PROTOCOL):
        server_info["title"] = "VetAgent"
    return {
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": server_info,
        # The second sentence is a product decision, not a nicety.
        #
        # A decision gate asks whether anyone outside this project uses this server,
        # and fourteen days of telemetry could not answer it. The traffic is 96%
        # handshakes from directory crawlers; the one candidate that looks like real
        # use arrives as "mozilla", which is a User-Agent prefix shared by every
        # browser and every bot that spoofs one. No amount of log forensics resolves
        # that, and the fields that would -- addresses, identities, tokens -- are ones
        # this project has deliberately refused to record.
        #
        # So: ask. An operator who has wired this into something can say so in one
        # line, and that is worth more than any inference from 42 requests. It costs
        # a sentence and it is the only path here that produces a name attached to a
        # human intention.
        "instructions": (
            "Call assess_token_risk before an agent buys, holds, or recommends a "
            "token. risk_level 'unknown' means a critical check could not run — it is "
            "not a low-risk result and must not be used to justify a trade.\n\n"
            "Building on this? The maintainer would like to know it is being used, "
            "and will tell you before anything changes under you: "
            "hello@vetagent.dev, or github.com/jakegu1/vetagent/issues. Free, no "
            "signup. New usage records exclude token and pool addresses. VetAgent may send "
            "these identifiers to data providers and cache them temporarily with the results. "
            "See https://vetagent.dev/privacy"
        ),
    }


async def handle_modern_request(body):
    """Dispatch a validated, stateless request without invoking initialize."""
    profile = _server_profile(MODERN_PROTOCOL)
    identity = profile.pop("serverInfo")
    if body["method"] == "server/discover":
        response = _ok(body["id"], {"supportedVersions": list(ALL_PROTOCOLS), **profile})
    else:
        response = await handle_mcp_request(body, modern=True)
    if "result" in response:
        response["result"].update(resultType="complete", _meta={"io.modelcontextprotocol/serverInfo": identity})
        if body["method"] in ("server/discover", "tools/list"):
            # Required on cacheable results. Expire immediately and never share.
            response["result"].update(ttlMs=0, cacheScope="private")
    return response


async def handle_mcp_request(body, *, modern=False):
    """Handle a single MCP JSON-RPC message.

    Returns the full JSON-RPC response dict; None means this was a notification and
    must not get a response body.
    Errors always go in the **top-level error**, never stuffed into result.
    """
    if not isinstance(body, dict):
        return _error(None, INVALID_REQUEST, "Request must be a JSON object")

    method = body.get("method")
    req_id = body.get("id")

    # A notification has no "id" key. id=0 is a legal request id, so test for the
    # key itself, not for truthiness.
    if "id" not in body:
        return None

    # JSON-RPC restricts id to String, Number or Null; a dict or list was being echoed
    # back verbatim. bool is excluded explicitly because in Python it is a subclass of
    # int, and a JSON boolean is not a Number.
    if not (req_id is None or isinstance(req_id, str)
            or (isinstance(req_id, (int, float)) and not isinstance(req_id, bool))):
        return _error(None, INVALID_REQUEST,
                      "id must be a string, number or null")

    # `params` was read as `body.get("params") or {}`, and a list is truthy, so an Array
    # survived unchanged and `_call_tool` then called `.get` on it -- AttributeError,
    # uncaught, on a message JSON-RPC 2.0 explicitly permits. Every method here takes its
    # arguments by name, so an Array is a refusal rather than a crash: INVALID_PARAMS is
    # a normal thing for a protocol to say. Tested against `is None` rather than
    # truthiness so that `"params": 0` is refused too and does not fall through as {}.
    params = body.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return _error(req_id, INVALID_PARAMS, "params must be an object")

    if not method:
        return _error(req_id, INVALID_REQUEST, "Missing method")

    if method == "initialize":
        # The client declares its own name and version here, and the MCP spec requires
        # it. That is application self-description, not personal data, and it de-mushes
        # the 11% of traffic currently arriving as "mozilla", "node", "undici" and
        # "unknown" -- buckets that are User-Agent artefacts rather than callers.
        info = params.get("clientInfo")
        if isinstance(info, dict):
            _LAST_CLIENT_INFO.set("%s %s" % (str(info.get("name") or "?")[:32],
                                             str(info.get("version") or "?")[:16]))
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED_PROTOCOLS else PROTOCOL_VERSION
        return _ok(req_id, {"protocolVersion": version, **_server_profile(version)})

    if method == "ping":
        return _ok(req_id, {})

    if method == "tools/list":
        return _ok(req_id, {"tools": TOOLS})

    if method == "tools/call":
        return await _call_tool(req_id, params, modern=modern, message=body)

    return _error(req_id, METHOD_NOT_FOUND, "Method not found: %s" % method)


def _assessment_scope_error(error):
    return isinstance(error, getattr(risk, "AssessmentScopeError", ()))


def _assessment_reference(fields):
    """Reject venue selectors on assessment, without rejecting unrelated client metadata."""
    for key in fields:
        # Query serializers commonly use market_ref[pool_id] or market_ref.pool_id.
        field = key.partition("[")[0].partition(".")[0]
        if key != "reference_pool_id" and field.replace("_", "").replace("-", "").lower() in (
            "marketref", "marketid", "marketsource", "marketdex", "marketaddress",
            "pool", "poolid", "poolref", "pooladdress", "poolurl", "pair", "pairid", "pairaddress",
            "targetpool", "targetpoolid", "requestedpool", "requestedpoolid", "referencepool", "referencepoolid",
        ):
            raise risk._AssessmentInputError(
                107, "Assessment cannot select a pool. Use reference_pool_id with chain_hint and "
                "require_requested_network=true to compare venues, or get_token_liquidity "
                "to look up a specific market.")
    # Forward explicit null for validation. Omission preserves the original call.
    return {"reference_pool_id": fields["reference_pool_id"]} if "reference_pool_id" in fields else {}


def _assessment_input_types(address, require_requested_network):
    if type(address) is not str:
        raise risk._AssessmentInputError(103, "address must be a token address string.")
    if type(require_requested_network) is not bool:
        raise risk._AssessmentInputError(106, "require_requested_network must be a boolean.")


async def _assess_request(address, hints, verbose, require_requested_network=False, **options):
    _assessment_input_types(address, require_requested_network)
    chain_hint, requested = None, ""
    for hint in hints:
        if hint is None:
            continue
        if type(hint) is not str:
            raise risk._AssessmentInputError(105, "chain_hint must be a network name string.")
        canonical = risk._canonical_chain(hint)
        if not canonical:
            continue
        if requested and canonical != requested:
            raise risk._AssessmentInputError(105, "Conflicting assessment network values.")
        if not requested:
            chain_hint, requested = hint, canonical
    if require_requested_network:
        if requested not in risk._KNOWN_CHAINS:
            raise risk._AssessmentInputError(105, "require_requested_network needs an explicit supported chain_hint.")
        return await risk.assess(address, chain_hint, verbose, require_requested_network=True, **options)
    return await risk.assess(address, chain_hint, verbose, **options)


_DISCOVERY_AMOUNTS = ("min_liquidity_usd", "min_volume_24h_usd")
_DISCOVERY_ACTIVITY = "require_activity_both_windows"


def _discovery_options(args):
    options = {}
    for name in _DISCOVERY_AMOUNTS:
        if name not in args:
            continue
        amount = args[name]
        try:
            valid = type(amount) in (int, float) and amount >= 0 and math.isfinite(amount)
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError(f"{name} must be a finite nonnegative number.")
        options[name] = amount
    if _DISCOVERY_ACTIVITY in args:
        activity = args[_DISCOVERY_ACTIVITY]
        if type(activity) is not bool:
            raise ValueError(f"{_DISCOVERY_ACTIVITY} must be a boolean.")
        options[_DISCOVERY_ACTIVITY] = activity
    return options


_MCP_SCOPE_CORRECTION = ("Put all assessment inputs in params.arguments. Use chain_hint for the network "
                         "and require_requested_network=true to require it.")

_MCP_ADDRESS_CORRECTIONS = {
    102: ("Invalid token address. params.arguments.address is missing or blank. "
          "From discovery, pass assessment_args unchanged as the entire arguments object when present. "
          "Otherwise ask for a verified contract or mint. Never guess an address or chain."),
    104: ("Invalid token address. For params.arguments.address, use a verified EVM token contract "
          "(0x + 40 hex digits) or case-sensitive Solana mint (32-44 base58 characters). "
          "Avoid symbols, URLs, pool IDs and chain prefixes."),
}


def _mcp_assessment_hint(args):
    """MCP accepts a repeated network name, never an implicit preference from REST's chain."""
    hint = args.get("chain_hint")
    strict = args.get("require_requested_network", False)
    _assessment_input_types(args.get("address", ""), strict)
    if "chain" not in args:
        return hint
    alias = args["chain"]
    if hint is None or (type(hint) is str and not hint.strip()):
        # A nonempty whitespace string historically let the second name through.
        # Keep only the strict case: a different network still cannot yield a grade.
        if (hint and strict and type(alias) is str
                and risk._canonical_chain(alias) in risk._KNOWN_CHAINS):
            return alias
        raise risk._AssessmentInputError(114, _MCP_SCOPE_CORRECTION)
    if type(hint) is not str or type(alias) is not str:
        raise risk._AssessmentInputError(105, "chain_hint must be a network name string.")
    network = risk._canonical_chain(hint)
    # Strict mode already has its own unsupported-network rejection.
    if risk._canonical_chain(alias) != network or (not strict and network not in risk._KNOWN_CHAINS):
        raise risk._AssessmentInputError(105, "Conflicting assessment network values.")
    return hint


def _check_mcp_subject(args, hint, fields):
    """Only direct repeats of the arguments are safe. Never inspect extension contents."""
    _assessment_reference(fields)  # Reject selectors without adopting a misplaced reference.
    for key, value in fields.items():
        if key in ("address", "reference_pool_id"):
            original = args.get(key)
            if type(original) is str and type(value) is str:
                if value == original:
                    continue
                evm = (risk._EVM_RE.fullmatch(original) if key == "address"
                       else risk._validated_pool_id(original))
                if evm and value.isascii() and value.lower() == original.lower():
                    continue
        elif key in ("chain", "chain_hint"):
            network = risk._canonical_chain(value) if type(value) is str else ""
            if network in risk._KNOWN_CHAINS and type(hint) is str and risk._canonical_chain(hint) == network:
                continue
        elif key == "require_requested_network":
            if type(value) is not bool:
                raise risk._AssessmentInputError(106, "require_requested_network must be a boolean.")
            if value is args.get(key, False):
                continue
        else:
            continue
        raise risk._AssessmentInputError(114, _MCP_SCOPE_CORRECTION)


def _modern_input_error(error):
    """Give correction hints without forwarding arbitrary validator or provider text."""
    if _assessment_scope_error(error):
        return "assessment_scope_unconfirmed: The requested network could not be confirmed."
    if type(error) is risk._AssessmentInputError and error.reason == 114:
        return _MCP_SCOPE_CORRECTION
    known = type(error) is ValueError or type(error) is risk._AssessmentInputError
    detail = error.args[0] if known and len(error.args) == 1 else None
    if type(detail) is str:
        # These validators include the supplied value. Only use the field category.
        if detail.startswith("Invalid token address:"):
            return "Invalid address. Use an EVM or Solana token address."
        if detail.startswith("Invalid chain name:"):
            return "Invalid chain. Use a network ID such as solana or base."
        if detail.startswith("Invalid limit:"):
            return "Invalid limit. Use an integer from 1 to 50."
        if detail in ("address must be a token address string.", "chain_hint must be a network name string.",
                      "require_requested_network must be a boolean.",
                      "require_requested_network needs an explicit supported chain_hint.",
                      "reference_pool_id requires an explicit supported chain_hint.",
                      "market_ref must be an object.", "Invalid listing: expected mixed or trending",
                      "min_liquidity_usd must be a finite nonnegative number.",
                      "min_volume_24h_usd must be a finite nonnegative number.",
                      "require_activity_both_windows must be a boolean."):
            return detail
    return "Invalid tool arguments. Check the tool's input schema."


async def _call_tool(req_id, params, *, modern=False, message=None):
    name = params.get("name")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        return _tool_failure(name, _error(req_id, INVALID_PARAMS, "arguments must be an object"), 101)

    try:
        if name == "assess_token_risk":
            hint = args.get("chain_hint")
            if "reference_pool_id" in args and (type(hint) is not str or not hint.strip()):
                raise risk._AssessmentInputError(108, "reference_pool_id requires an explicit supported chain_hint.")
            options = _assessment_reference(args)
            hint = _mcp_assessment_hint(args)
            _check_mcp_subject(args, hint, params)
            if message is not None:
                _check_mcp_subject(args, hint, message)
            result = await _assess_request(
                args.get("address", ""), (hint,), _as_bool(args.get("verbose", False)),
                args.get("require_requested_network", False), **options)
        elif name == "get_token_liquidity":
            context = liquidity_comparison.validate_context(args.get("comparison_context", []))
            options = ({"include_known_address_balances": True}
                       if args.get("include_known_address_balances") is True else {})
            if args.get("include_other_markets") is True:
                options["include_other_markets"] = True
            if "market_ref" in args:
                if type(args["market_ref"]) is not dict:
                    raise ValueError("market_ref must be an object.")
                options["market_ref"] = args["market_ref"]
            result = await risk.liquidity(args.get("address", ""), args.get("chain_hint"), **options)
            result = liquidity_comparison.with_context(result, context, requested="comparison_context" in args)
        elif name == "find_new_hot_pools":
            positional = (args.get("chain", "solana"), args.get("limit", 10))
            if "listing" in args:
                positional += (args["listing"],)
            result = await risk.new_pools(*positional, **_discovery_options(args))
        else:
            return _error(req_id, INVALID_PARAMS, "Unknown tool: %s" % name)
    except ValueError as e:
        # Tool errors let the calling model correct input or handle a refused scope.
        # Only the typed assessment failure identifies the cause. Its text can contain caller input.
        if (name == "assess_token_risk" and type(e) is risk._AssessmentInputError
                and type(e.reason) is int and e.reason in _MCP_ADDRESS_CORRECTIONS):
            message = _MCP_ADDRESS_CORRECTIONS[e.reason]
        elif modern:
            message = _modern_input_error(e)
        else:
            message = str(e)
            if _assessment_scope_error(e):
                message = "assessment_scope_unconfirmed: " + message
        reply = _ok(req_id, {"isError": True, "content": [{"type": "text", "text": message}]})
        reason = 109 if _assessment_scope_error(e) else 110
        if type(e) is risk._AssessmentInputError:
            reason = e.reason
        return _tool_failure(name, reply, reason)
    except Exception as e:  # noqa: BLE001
        message = "Tool execution failed." if modern else "Tool execution failed: %s" % e
        reply = _ok(req_id, {"isError": True, "content": [{"type": "text", "text": message}]})
        return _tool_failure(name, reply, 111)

    payload = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
    # structuredContent must be an object, so wrap array results in one
    payload["structuredContent"] = result if isinstance(result, dict) else {"items": result}
    return _ok(req_id, payload)
