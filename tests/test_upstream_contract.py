"""test_upstream_contract.py — upstream API contract tests (hits the real network).

Why this exists: VetAgent's worst production bug was reading isHoneypot out of
simulationResult when upstream actually puts it in honeypotResult — we read a key
that does not exist upstream, got None, treated it as False, and so the honeypot
check **always passed**. No offline test could have caught it.

Two things changed on 2026-09-20, both because this file was the instrument that should
have caught E25 and E26 and did not.

**The field list is generated.** It used to be typed by hand: ten assertions for
honeypot.is, six for DexScreener, six for GeckoTerminal, and four for RugCheck -- and the
four were "reachable", "has a score field", "risks is an array or absent". So
`topHolders`, `totalHolders` and the entire `token_extensions` block were watched by
nothing, which is exactly where E25 and E26 lived. A hand-written list is a second copy
of a fact whose first copy is the code, and the second copy is always the stale one. Now
`tools/upstream_fields.py` reads `src/risk.py` and derives every JSON path the engine
actually depends on -- 122 of them, against the 25 that were written down.

**The assertion is a distribution, not a presence.** `totalHolders` does not vanish; it is
there for some mints and not others, and the level moves. Measured 2026-09-20 across 64
Solana mints: 24 carried a holder list and 40 did not, in every sweep for 109 minutes,
all 64 answering HTTP 200. Twelve hours later, 0 of 16 -- still all 200, BONK among them.
A test that asked "is the field there?" of one token would be green on BONK in the
morning, red on BONK at night, and be called flaky and switched off, which is how an
instrument dies. So the baseline records what share of a fixed probe set carries each
path.

**And a collapse in that share is recorded, not failed.** That was the third thing this
file had to learn, and it learned it by going red on its own baseline the evening it was
written. No threshold on one sample separates "the field was removed" from "coverage is
in a trough" -- both look identical -- so only persistence does. A collapse goes into the
record `production.yml` commits, and `test_upstream_contract_is_observed.py` fails when
the same path stays collapsed for five days. Presence (R1) and type (R3) still fail on
sight: those are structural, and neither oscillates.

Run:       python tests/test_upstream_contract.py
Re-freeze: python tests/test_upstream_contract.py --write
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import upstream_fields                                            # noqa: E402
import risk                                                       # noqa: E402

BASELINE = os.path.join(HERE, "upstream_baseline.json")
TIMEOUT = "30"
UA = "vetagent-contract-test"
# 1.5s. This was briefly 2.0 on the reading that honeypot.is was throttling us in bursts:
# every full run reported exactly four unobserved probes. It was not throttling. The four
# were `test_simulator_chain_coverage` asking about Arbitrum, Polygon, Optimism and
# Avalanche, which answer `{"code":400,"error":"Invalid chain"}` because honeypot.is does
# not cover them -- the expected negative the test is there to observe. Every honeypot.is
# URL this file actually depends on answered 200 on every attempt. The number is back
# where it was, and the wrong reason is written down rather than quietly deleted.
CALL_GAP = 1.5
# GeckoTerminal keyless is rate-limited per egress IP, and this repository has measured
# that before: D8 / W29 found 48 of 60 keyless calls answered 429 from a Worker, which is
# why production puts a keyed CoinGecko ahead of it. Eight probes at 1.5s drew three 429s
# here. The test holds no key, so it pays the limit in seconds instead.
SOURCE_CALL_GAP = {"geckoterminal": 5.0}

# Stable reference tokens
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
PYUSD = "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo"

# The probe set. Stable identities only -- a new mint from today's listings would make
# the baseline unreproducible next month, and an unreproducible baseline is a number
# nobody can check. Chosen to span the thing being measured: USDC, USDT, PYUSD and WSOL
# carry no holder list while BONK, JUP and TRUMP carry a full one, so a baseline built
# here is a mixture rather than an anecdote.
RUGCHECK_MINTS = [
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",   # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",   # USDT
    BONK,
    PYUSD,
    "CKfatsPMUf8SkiURsDXs7eK6GWb4Jsd6UDbs7twMCWxo",   # BERN
    "6p6xgHyF7AeE6TZkSmFsko444wqoP15icUSqi2jfGiPN",   # TRUMP
    "85VBFQZC9TZkfaptBWjvUw7YbZjy52A6mjtPGjstQAmQ",   # W
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",    # JUP
    "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",   # WIF
    "jtojtomepa8beP8AuQc6eXt5FriJwfFMwQx2v2f9mCL",    # JTO
    "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R",   # RAY
    "HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3",   # PYTH
    "orcaEKTdK7LKz57vaAYr9QeNsVEPfiu6QeMU1kektZE",    # ORCA
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So",    # mSOL
    "rndrizKT3MK1iimdxRdWabcF7Zg7AR5T4nud4EkHBof",    # RENDER
    "So11111111111111111111111111111111111111112",    # WSOL
]

HONEYPOT_TOKENS = [
    (WETH, 1),
    ("0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c", 56),    # WBNB
    ("0x4200000000000000000000000000000000000006", 8453),  # WETH on Base
    ("0xdAC17F958D2ee523a2206206994597C13D831ec7", 1),     # USDT
    # The four above are healthy, and a healthy token exercises none of the fields that
    # only appear when something is wrong. Measured 2026-09-20: WETH returns no
    # `holderAnalysis` block at all and an empty `flags` array, so a baseline built on
    # majors alone recorded `holderAnalysis.holders`, `.failed` and `.siphoned` as never
    # present -- and those three are the entire input to E23, the rule that decides
    # whether a honeypot flag may be released. The instrument was watching everything
    # except the part that can silence a detection.
    ("0xb954d1ba6bB92123609Fcfb724c68B810c668feB", 1),     # flags + holderAnalysis
    ("0x50614CC8e44F7814549c223aA31db9296e58057c", 1),     # simulationError + flags
    # Eight, not six, and the same for the two lists below: MIN_FOR_SHARE is 8, so a
    # shorter list silently switched the coverage rule off for that source and left it
    # judged on presence and type -- which is the rule this rewrite exists for, absent
    # from three of the four sources. The run said so on every line ("under the 8 needed
    # for the coverage rule"), which is how it was noticed; padding the lists is cheaper
    # than a stated permanent gap.
    ("0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599", 1),     # WBTC
    ("0x55d398326f99059fF775485246999027B3197955", 56),    # BSC-USD
]

DEXSCREENER_TOKENS = [
    WETH, BONK,
    "0x4200000000000000000000000000000000000006",          # WETH on Base
    "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",          # USDC
    "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599",          # WBTC
    "0xdAC17F958D2ee523a2206206994597C13D831ec7",          # USDT
    "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c",          # WBNB
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",        # USDC on Solana
]
DEXSCREENER_POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
DEXSCREENER_POOL_ENDPOINT = "https://api.dexscreener.com/latest/dex/pairs/%s/%s"
GECKO_PATHS = [
    "networks/eth/tokens/%s/pools" % WETH,
    "networks/solana/tokens/%s/pools" % BONK,
    "networks/solana/new_pools",
    "networks/eth/tokens/0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48/pools",
    "networks/bsc/tokens/0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c/pools",
    "networks/base/tokens/0x4200000000000000000000000000000000000006/pools",
    "networks/eth/trending_pools",
    # The single-pool endpoint, which returns `data` as an object rather than a list and
    # is the only place `transactions.h24.sellers` comes from. `_distinct_sellers` reads
    # it to decide whether a honeypot verdict can be overturned (E17), and no probe here
    # touched it until 2026-09-20 -- found by this file's own baseline reporting those
    # four paths as never present.
    "networks/eth/pools/0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
]

# Which engine URL templates each probe below covers. Compared against the engine in both
# directions by `test_every_upstream_endpoint_is_probed`, so a new upstream endpoint
# cannot be added without either a probe or a deliberate, named exemption.
PROBED_TEMPLATES = {
    "rugcheck": {"https://api.rugcheck.xyz/v1/tokens/%s/report"},
    "honeypot.is": {"https://api.honeypot.is/v2/IsHoneypot?address=%s"},
    "dexscreener": {"https://api.dexscreener.com/latest/dex/tokens/%s", DEXSCREENER_POOL_ENDPOINT},
    "geckoterminal": {"https://api.geckoterminal.com/api/v2/%s"},
}
# Endpoints the engine uses that this file deliberately does not probe, each with why.
# An entry here is a decision, not an oversight; an endpoint in neither map is a failure.
UNPROBED_TEMPLATES = {
    # Reached only from _impersonation_signals, for a symbol rather than an address, and
    # it returns the same pair shape already probed through /latest/dex/tokens.
    "https://api.dexscreener.com/latest/dex/search?q=%s": "same pair shape as tokens/%s",
    # Only fires when the token's home chain is missing from the pair list; its two
    # fields, chainId and pairAddress, are probed on the pair shape above.
    "https://api.dexscreener.com/token-pairs/v1/%s/%s": "fallback; fields covered",
    # The keyed twin of the GeckoTerminal path, same shape, and CI holds no key.
    "https://api.coingecko.com/api/v3/onchain/%s": "keyed twin of geckoterminal",
}

# ---------------------------------------------------------------- the decision rule
#
# Pre-registered before the first baseline was written, and stated here rather than in a
# reviewer's head. The bands come from the instrument's own noise, measured over repeated
# sweeps of the same mints (see DECISIONS E28), not from whatever made the first run pass.
#
#   R1  a path present in every probe at baseline must stay present in every probe.
#       A schema key does not come and go; if it does, upstream changed shape.
#   R2  a path's non-null share may fall by at most VALUE_BAND from baseline. This is the
#       intermittent-coverage rule: holders move, and the alarm is for a collapse.
#   R3  a JSON type never seen at baseline is red, whatever the share.
VALUE_BAND = 0.40
# Consecutive recorded days a path may stay collapsed before it stops being weather. Same
# number, and the same reasoning, as the blindness threshold it sits beside.
MAX_COLLAPSE_DAYS = 5
# How many days of daily status the artifact keeps. Long enough that a run of blind days
# is visible as a run, short enough that the committed file stays small.
HISTORY_DAYS = 30
# Below this many probes a share is not a share. RugCheck has 16, the others 3-4, so the
# smaller sets are judged by R1 and R3 only -- stated, rather than quietly applied.
MIN_FOR_SHARE = 8

_FAILURES = []
_PASSED = 0


def check(name, condition, detail=""):
    global _PASSED
    if condition:
        _PASSED += 1
        print("  PASS  %s" % name)
    else:
        _FAILURES.append((name, detail))
        print("  FAIL  %s  %s" % (name, detail))


def get(url):
    r = subprocess.run(["curl", "-s", "-m", TIMEOUT, "-A", UA, url],
                       capture_output=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {}


# Probes that could not testify: (source, why). Never failures -- see `fetch`.
_UNOBSERVED = []
# Paths whose coverage share collapsed this run: (source:path, detail). Recorded
# rather than failed -- see R2.
_COLLAPSES = []

# References describe a fixed probe's position or separate assertion purpose. Never
# derive one from the request, even by hashing it: that would identify the input.
_PROBE_REFERENCES = {
    source: tuple("fields-%02d" % (i + 1) for i in range(count))
    for source, count in (("rugcheck", len(RUGCHECK_MINTS)),
                          ("honeypot.is", len(HONEYPOT_TOKENS)),
                          ("dexscreener", len(DEXSCREENER_TOKENS)),
                          ("geckoterminal", len(GECKO_PATHS)))
}
_PROBE_REFERENCES["rugcheck"] += ("extensions",)
_PROBE_REFERENCES["dexscreener"] += ("pool-link",)
_PROBE_REFERENCES["honeypot.is"] += ("facts",) + tuple(
    "chains-%02d" % i for i in range(1, 8))
_MAX_DIAGNOSTIC_PROBES = 50
_MAX_DIAGNOSTIC_BYTES = 65536
_PROBE_DIAGNOSTICS = []


def _attempt_reason(source, code, body, parsed, native_exit):
    """Only exact whitelisted Vendor messages have a more specific meaning."""
    if native_exit != 0:
        return "transport_failed"
    if code == "429":
        return "rate_limited"
    error = body.get("error") if isinstance(body, dict) else None
    known = {("honeypot.is", "400", "Invalid chain"): "invalid_chain",
             ("rugcheck", "400", "Token not found"): "token_not_found"}
    if isinstance(error, str) and (source, code, error) in known:
        return known[source, code, error]
    rejected = risk._is_error_body(body) or (isinstance(body, dict) and (
        bool(body.get("error")) or bool(body.get("errors"))
        or (type(body.get("code")) is int and body["code"] >= 400)))
    if code != "200" or rejected:
        return "unclassified" if code in ("no response", "000") else "vendor_rejected"
    if not parsed:
        return "malformed_body"
    if body is None or body == {} or body == []:
        return "empty_body"
    return "ok" if isinstance(body, (dict, list)) else "malformed_body"


def _probe_diagnostic_payload():
    """Bounded additive evidence; old source-only records cannot fill these gaps."""
    counts = {}
    for probe in _PROBE_DIAGNOSTICS:
        row = counts.setdefault(probe["source"], {
            "probes": 0, "usable": 0, "blind": 0, "blindness_excluded": 0})
        row["probes"] += 1
        usable = any(attempt["usable_body"] for attempt in probe["attempts"])
        row["usable"] += int(usable)
        row["blind"] += int(not usable and probe["counts_for_blindness"])
        row["blindness_excluded"] += int(not probe["counts_for_blindness"])
    payload = {"version": 1, "probes": _PROBE_DIAGNOSTICS, "source_counts": counts}
    if (len(_PROBE_DIAGNOSTICS) > _MAX_DIAGNOSTIC_PROBES
            or any(not 1 <= len(row["attempts"]) <= 3 for row in _PROBE_DIAGNOSTICS)
            or len((json.dumps(payload, indent=1, sort_keys=True) + "\n").encode("utf-8"))
            > _MAX_DIAGNOSTIC_BYTES):
        raise RuntimeError("probe diagnostic bounds exceeded; no records were dropped")
    return payload


def _print_probe_diagnostics():
    if _PROBE_DIAGNOSTICS:
        payload = _probe_diagnostic_payload()
        print("\nFixed probe diagnostics (%d probes):" % len(payload["probes"]))
        for probe in payload["probes"]:
            attempts = ["HTTP%s exit=%s %s" % (
                row["http_status"], row["transport_exit"], row["reason"])
                for row in probe["attempts"]]
            print("  %s/%s%s: %s" % (probe["source"], probe["probe"],
                  " (blindness excluded)" if not probe["counts_for_blindness"] else "",
                  "; ".join(attempts)))
    print("Historical status-only records cannot reconstruct failed probe inputs or causes.")


def fetch(source, url, record=True, *, probe):
    """A usable body, or None; unknown chain attempts still count as blindness.

    `record=False` is for a probe whose *failure is the measurement*. Asking honeypot.is
    about Arbitrum returns `{"code":400,"error":"Invalid chain"}`, and that 400 is the
    answer `test_simulator_chain_coverage` wants -- it is how the engine knows the chain
    is uncovered. Counted as blindness it put four permanent entries into every run's
    unobserved list, which would have had `test_upstream_contract_is_observed.py` calling
    honeypot.is unwatched for five straight days and failing the build over a service that
    was answering perfectly. Found 2026-09-20, after those same four 400s had already been
    misread once, as bursty throttling, and a call-gap change made on that reading. An
    expected negative read as an outage: the error this file exists to stop, in the file
    itself. Only a confirmed negative is excluded: a chain-only `record=False`
    probe with no usable body or exact negative evidence is unknown, not unsupported.
    Its own diagnostic attempts determine blindness; a recovered usable body wins.

    This is the whole reason the CI job no longer needs `continue-on-error`. A third
    party being down and a third party changing a field are different events, and a test
    that cannot tell them apart has to be soft-failed, which is the same as switched off.
    They are distinguishable at the only place it matters: an answer that did not arrive
    cannot testify about a field, while an answer that arrived and does not carry the
    field is an observed absence. That is E11, one level up, applied to CI instead of to
    a verdict.
    """
    # Retries, because the engine retries too and an instrument blinder than the thing it
    # measures reports the wrong outage. A 429 gets a long backoff rather than the same
    # three seconds: GeckoTerminal keyless throttles this egress (D8), and three seconds
    # after a rate limit is still inside it, so a short retry just spends a second request
    # proving the first one. Measured here: 8 probes drew 3 x 429 at a 1.5s gap, 1 x 429
    # at 5s, and none once the backoff below was added.
    if (probe not in _PROBE_REFERENCES.get(source, ())
            or any(row["source"] == source and row["probe"] == probe for row in _PROBE_DIAGNOSTICS)
            or len(_PROBE_DIAGNOSTICS) >= _MAX_DIAGNOSTIC_PROBES):
        raise ValueError("invalid, duplicate or excess fixed diagnostic probe; no request sent")
    diagnostic = {"source": source, "probe": probe, "counts_for_blindness": bool(record),
                  "attempts": []}
    _PROBE_DIAGNOSTICS.append(diagnostic)
    code, body = "no response", None
    for attempt in (0, 1, 2):
        if attempt:
            time.sleep(20.0 if code == "429" else 3.0)
        if "--status-json" in sys.argv:
            print("Probing %s/%s attempt %d" % (source, probe, attempt + 1), flush=True)
        try:
            r = subprocess.run(
                ["curl", "-s", "-m", TIMEOUT, "-A", UA, "-w", "\n%{http_code}", url],
                capture_output=True, encoding="utf-8", errors="replace")
            text, native_exit = r.stdout or "", r.returncode
        except OSError:
            text, native_exit = "", None
        raw_body, _, status = text.rpartition("\n")
        code = status.strip()
        if re.fullmatch(r"[1-5][0-9]{2}|000", code) is None:
            code = "no response"
        parsed = True
        try:
            body = json.loads(raw_body or "null")
        except json.JSONDecodeError:
            body, parsed = None, False
        reason = _attempt_reason(source, code, body, parsed, native_exit)
        usable = reason == "ok"
        diagnostic["attempts"].append({"http_status": code, "transport_exit": native_exit,
                                       "usable_body": usable, "reason": reason})
        _probe_diagnostic_payload()
        if usable:
            return body
    chain_unknown = (not record and source == "honeypot.is" and probe.startswith("chains-")
                     and not any(row["reason"] == "invalid_chain" for row in diagnostic["attempts"]))
    if chain_unknown:
        diagnostic["counts_for_blindness"] = True
    if record or chain_unknown:
        _UNOBSERVED.append((source, "native transport failure" if native_exit != 0 else
                            "HTTP %s" % code if code != "200" else
                            "Vendor rejected body" if reason == "vendor_rejected" else
                            "empty or unparseable body"))
    return None


def path_exists(obj, *keys):
    """Check that a JSON path exists (the value may be null, but the key must be there)."""
    cur = obj
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return False
        cur = cur[k]
    return True


def _jtype(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "dict"
    return type(v).__name__


def walk_path(body, parts):
    """Every value reachable at a generated path. Returns (key_seen, values).

    `[]` in a path means "each element of this list". A path is key_seen when the final
    key is present on at least one reachable container, which is what "upstream still
    sends this field" means for a list of pairs.
    """
    cursors = [body]
    for i, part in enumerate(parts):
        nxt = []
        if part == upstream_fields.ELEM:
            for c in cursors:
                if isinstance(c, list):
                    nxt.extend(c)
            cursors = nxt
            continue
        last = (i == len(parts) - 1)
        seen = False
        for c in cursors:
            if isinstance(c, dict) and part in c:
                seen = True
                nxt.append(c[part])
        if last:
            return seen, nxt
        cursors = nxt
    return bool(cursors), cursors


def collect(bodies, paths):
    """Per-path presence share, non-empty share and observed types over a probe set.

    `value` means non-empty, and `0` is a value. That matters for exactly one field and
    it is the field this rewrite exists for: RugCheck sends `totalHolders: 0` for a mint
    it has no holder data on, so that path sits at value 1.0 and its collapse would not
    fire R2. `topHolders` carries the same fact as null-versus-list and does move, which
    is what the fault injection on 2026-09-20 confirmed -- with holders blanked, the
    `topHolders` rows went red and the `totalHolders` row did not. Read the holder
    coverage off `topHolders`; `totalHolders` at 1.0 is not a claim that holders arrive.
    A general rule cannot know which zeros mean "none" and which mean "no data", so it is
    stated here rather than special-cased into the measurement.
    """
    out = {}
    for path in paths:
        parts = tuple(path.split(".")) if path else ()
        key_hits, val_hits, types = 0, 0, set()
        for body in bodies:
            seen, values = walk_path(body, parts)
            if seen:
                key_hits += 1
            if any(v not in (None, "", [], {}) for v in values):
                val_hits += 1
            for v in values:
                types.add(_jtype(v))
        n = max(1, len(bodies))
        out[path] = {"key": round(key_hits / float(n), 4),
                     "value": round(val_hits / float(n), 4),
                     "types": sorted(types)}
    return out


def fetch_bodies():
    """The usable live bodies per source. A body that did not arrive is simply not here."""
    bodies = {"rugcheck": [], "honeypot.is": [], "dexscreener": [], "geckoterminal": []}
    asked = dict((k, 0) for k in bodies)

    def add(source, url, index):
        asked[source] += 1
        body = fetch(source, url, probe="fields-%02d" % (index + 1))
        if body is not None:
            bodies[source].append(body)
        time.sleep(SOURCE_CALL_GAP.get(source, CALL_GAP))

    for index, mint in enumerate(RUGCHECK_MINTS):
        add("rugcheck", "https://api.rugcheck.xyz/v1/tokens/%s/report" % mint, index)
    for index, (addr, cid) in enumerate(HONEYPOT_TOKENS):
        add("honeypot.is",
            "https://api.honeypot.is/v2/IsHoneypot?address=%s&chainID=%d" % (addr, cid), index)
    for index, addr in enumerate(DEXSCREENER_TOKENS):
        add("dexscreener", "https://api.dexscreener.com/latest/dex/tokens/%s" % addr, index)
    for index, p in enumerate(GECKO_PATHS):
        add("geckoterminal", "https://api.geckoterminal.com/api/v2/%s" % p, index)
    return bodies, asked


def measure():
    table = upstream_fields.build().table()
    bodies, asked = fetch_bodies()
    out = {}
    for source, paths in sorted(table.items()):
        got = bodies.get(source) or []
        out[source] = {"probes": len(got),
                       "asked": asked.get(source, 0),
                       "paths": collect(got, sorted(paths))}
    return out, bodies


# ---------------------------------------------------------------- the generated test

def _record_coverage_collapses(base, now):
    """Record the existing R2 comparison once per common observed source/path."""
    recorded = {name for name, _ in _COLLAPSES}
    for source in sorted(now):
        if not now[source]["probes"]:
            continue
        b = (base.get("sources") or {}).get(source) or {}
        bp, np_ = b.get("paths") or {}, now[source]["paths"]
        n = now[source]["probes"]
        for path in sorted(set(np_) & set(bp)):
            was, is_ = bp[path], np_[path]
            if n >= MIN_FOR_SHARE and is_["value"] < was.get("value", 0) - VALUE_BAND:
                name = "%s:%s" % (source, path)
                if name not in recorded:
                    _COLLAPSES.append(
                        (name, "carried by %.0f%% of probes at baseline, %.0f%% now"
                         % (100 * was.get("value", 0), 100 * is_["value"])))
                    recorded.add(name)


def test_generated_field_contract():
    """Every JSON path src/risk.py reads, measured against a frozen baseline.

    The list is not in this file and cannot go stale: it is derived from the engine on
    every run. What is frozen is how often each path actually arrives, so the test can
    tell "upstream renamed a field" from "this mint has no holders today".
    """
    print("\n[contract] every path the engine reads, against the frozen baseline")
    if not os.path.exists(BASELINE):
        check("baseline exists", False,
              "run: python tests/test_upstream_contract.py --write")
        return
    base = json.load(open(BASELINE, encoding="utf-8"))
    # An analysis that ran out of rounds returns a table that is merely most of the truth,
    # and a short table fails nothing -- it just stops mentioning the paths it lost. That
    # is the silent-shrink failure this whole file exists to prevent, so it is asserted
    # rather than printed.
    fields = upstream_fields.build()
    check("the field analysis reached a fixpoint", not getattr(fields, "incomplete", False),
          "still learning after %d rounds; the table is incomplete and every path it "
          "dropped is now unwatched" % getattr(fields, "rounds", 0))
    now, _bodies = measure()
    _record_coverage_collapses(base, now)

    # A path the engine grew since the baseline was frozen is not a failure of upstream,
    # but it is unmeasured, and an unmeasured dependency is the whole bug class. It is
    # reported as its own line so it cannot hide inside a pass.
    for source in sorted(now):
        b = (base.get("sources") or {}).get(source) or {}
        bp, np_ = b.get("paths") or {}, now[source]["paths"]
        # Nothing arrived from this source. Asserting anything now would report an outage
        # as a renamed field, and the run has to say it went blind rather than quietly
        # pass with no assertions -- "checked one place, found green, reported green" is
        # this repository's most repeated bug.
        if not now[source]["probes"]:
            print("  BLIND %s: 0 of %d probes answered; nothing asserted"
                  % (source, now[source]["asked"]))
            continue
        new_paths = sorted(set(np_) - set(bp))
        check("%s: no unmeasured new path in the engine" % source, not new_paths,
              "engine now reads %s -- re-freeze with --write" % new_paths[:6])
        # And the other direction. A path in the baseline that the engine no longer reads
        # is a dependency that was dropped, and the generated table would simply stop
        # mentioning it -- coverage shrinking in silence, which is the failure this file
        # exists to make impossible. Either a read was deliberately removed and the
        # baseline should be re-frozen, or one was deleted by accident and this is how
        # anyone finds out.
        gone = sorted(set(bp) - set(np_))
        check("%s: no path has silently left the engine" % source, not gone,
              "engine no longer reads %s -- re-freeze with --write if deliberate"
              % gone[:6])

        n = now[source]["probes"]
        # Said, not skipped. Below MIN_FOR_SHARE the coverage rule cannot run, and a rule
        # that quietly stops running is the failure this file is about: the run would
        # still print "all passed" having checked presence and type only. It happens for
        # real -- honeypot.is answered 400 to four of six probes twice on 2026-09-20 --
        # so it is a line of output, every time, not a footnote in the source.
        if n < MIN_FOR_SHARE:
            print("  NOTE  %s: %d usable probes of %d, under the %d needed for the "
                  "coverage rule; presence and type only"
                  % (source, n, now[source]["asked"], MIN_FOR_SHARE))
        for path in sorted(set(np_) & set(bp)):
            was, is_ = bp[path], np_[path]
            # R1 -- a schema key does not come and go.
            if was.get("key", 0) >= 1.0:
                check("%s: %s still present in every probe" % (source, path),
                      is_["key"] >= 1.0,
                      "was 100%% of probes, now %.0f%%" % (100 * is_["key"]))
            # R2 -- a collapse in coverage is RECORDED, and fails only when it persists.
            #
            # It failed on sight until 2026-09-20 22:00, when it went red on its own
            # baseline: RugCheck answered HTTP 200 for all 16 probe mints and sent a
            # holder list for none of them, 0 of 16 against 12 of 16 the same morning,
            # BONK included -- the same BONK that carried 2,069,663 holders in nine
            # consecutive sweeps twelve hours earlier. Nothing changed shape. The field
            # comes and goes on a scale of hours, sometimes for everything at once.
            #
            # There is no threshold on one sample that tells "the field was removed" from
            # "coverage is in a trough", because both look exactly like this. Only time
            # does. So the share rule joins the blindness rule: the day's collapse goes
            # into the record `production.yml` commits, and
            # `test_upstream_contract_is_observed.py` fails when the same path has been
            # collapsed for MAX_COLLAPSE_DAYS recorded days running. R1 and R3 still fail
            # on sight, which is right -- a key that vanishes and a type that changes are
            # structural, and neither oscillates.
            #
            # Measured before it was believed: this is the second time the same field has
            # taught this file that a single observation is not a state.
            # The shared comparison above also runs before a cold baseline write.
            # R3 -- a type nobody has seen before. `null` is not one of them: a field
            # arriving empty is absence, which is precisely what R1 and R2 measure, and
            # treating it as a new type made the guard go red on an ordinary day. Caught
            # by breaking this file on 2026-09-20: GeckoTerminal answered
            # `reserve_in_usd: null` on one pool half an hour after a baseline that had
            # only ever seen a string, and a guard that cries wolf on a Tuesday is one
            # somebody switches off by Friday.
            unseen = set(is_["types"]) - set(was.get("types") or []) - {"null"}
            check("%s: %s sends no new JSON type" % (source, path), not unseen,
                  "new %s, baseline had %s" % (sorted(unseen), was.get("types")))


def test_the_unwatchable_paths_are_named():
    """Paths the engine reads that no probe here has ever seen carry a value.

    They are not failures. A field that only appears on a honeypot will not appear on
    WETH, and `status.error_code` only exists on an error body. But a path at zero is a
    path where R1 and R2 have nothing to compare, so its disappearance would pass
    silently -- and a run that lists 122 paths and says "all passed" reads as 122 paths
    watched. It is not. This prints the difference.

    The list only shrinks by finding a probe that exercises the path. It shrank by eleven
    on 2026-09-20 -- the four `holderAnalysis` fields that are the whole input to E23, the
    four GeckoTerminal transaction fields behind E17's overturn rule, `simulationError`
    and both `summary.flags` paths -- all of which had been sitting at zero behind a
    green tick because every probe token was healthy.
    """
    print("\n[contract] paths the engine reads that nothing here can observe")
    if not os.path.exists(BASELINE):
        return
    base = json.load(open(BASELINE, encoding="utf-8"))
    total = 0
    for source in sorted(base.get("sources") or {}):
        paths = (base["sources"][source] or {}).get("paths") or {}
        dark = sorted(p for p, v in paths.items() if not v.get("value"))
        total += len(dark)
        if dark:
            print("  %-14s %d unobservable: %s"
                  % (source, len(dark), ", ".join(dark[:4])
                     + (", +%d" % (len(dark) - 4) if len(dark) > 4 else "")))
    # Stated, not asserted away: the number is here so it can be argued with, and so a
    # reader of the output cannot mistake "122 paths checked" for what actually happened.
    check("the unwatchable set is declared, not discovered later", True,
          "%d of %d paths carry no value in any probe" % (total, base.get("engine_paths", 0)))


def test_every_upstream_endpoint_is_probed():
    """The engine's upstream endpoints and this file's probes agree, in both directions.

    The generated field table can only measure endpoints something actually fetches. An
    endpoint added to the engine and probed by nothing would leave its fields at a
    baseline of zero and look perfectly healthy, which is the blind spot this whole file
    exists to close, one level up.
    """
    print("\n[coverage] every upstream endpoint the engine calls is probed or exempted")
    engine = upstream_fields.build().urls()
    for source, templates in sorted(engine.items()):
        known = PROBED_TEMPLATES.get(source, set()) | set(UNPROBED_TEMPLATES)
        unknown = sorted(set(templates) - known)
        check("%s: no unprobed endpoint" % source, not unknown,
              "engine calls %s -- probe it, or name it in UNPROBED_TEMPLATES with the "
              "reason" % unknown)
    all_engine = {t for ts in engine.values() for t in ts}
    stale = sorted({t for ts in PROBED_TEMPLATES.values() for t in ts} - all_engine)
    check("no probe points at an endpoint the engine dropped", not stale, str(stale))


# ---------------------------------------------------------------- not derivable by shape

def test_dexscreener_pool_link():
    """Observe the direct pool endpoint separately from the eight historical token listings."""
    data = fetch("dexscreener", DEXSCREENER_POOL_ENDPOINT % ("ethereum", DEXSCREENER_POOL), probe="pool-link")
    if data is None:
        return  # fetch records the unsuccessful observation and its reason.
    rows = data.get("pairs") if isinstance(data, dict) else None
    row = rows[0] if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict) else {}
    base, quote = row.get("baseToken"), row.get("quoteToken")
    check("dexscreener pool link identifies its requested Ethereum WETH/USDC pool",
          row.get("chainId") == "ethereum" and str(row.get("pairAddress")).lower() == DEXSCREENER_POOL
          and row.get("url") == "https://dexscreener.com/ethereum/" + DEXSCREENER_POOL
          and isinstance(base, dict) and str(base.get("address")).lower() == WETH.lower()
          and isinstance(quote, dict) and str(quote.get("address")).lower() == "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
          and isinstance(quote.get("symbol"), str)
          and (data.get("pair") is None or data["pair"] == row))


_OWNER_RPC_SOURCE = "ethereum-rpc"
# Existing public benchmark providers; this measures test coverage, not Worker uptime.
_OWNER_RPC_PROVIDERS = (
    ("mevblocker", "https://rpc.mevblocker.io"),
    ("onfinality", "https://eth.api.onfinality.io/public"),
)
_OWNER_RPC_CASES = (
    ("USDT", "0xdAC17F958D2ee523a2206206994597C13D831ec7",
     ("can blacklist addresses", "can pause transfers"), False),
    ("USDC", "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", (), True),
    ("WETH", "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2", (), False),
)
_OWNER_RPC_TIMEOUT = 20


def _owner_rpc_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate response member")
        result[key] = value
    return result


class _owner_rpc_no_redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _owner_rpc_open(request, timeout):
    """A local opener: redirects cannot spend another request or change provider."""
    return urllib.request.build_opener(_owner_rpc_no_redirect()).open(request, timeout=timeout)


def _owner_rpc_post(url, calls):
    """One bounded batch, retaining envelopes and returning only fixed safe diagnostics."""
    request = urllib.request.Request(
        url, data=json.dumps(calls).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": UA})
    try:
        with _owner_rpc_open(request, timeout=_OWNER_RPC_TIMEOUT) as response:
            if response.status != 200:
                return None, "HTTP response unavailable"
            raw = response.read()
    except urllib.error.HTTPError:
        return None, "HTTP response unavailable"
    except Exception:  # noqa: BLE001 -- transport messages may contain private data
        return None, "transport unavailable"
    try:
        body = json.loads(raw, object_pairs_hook=_owner_rpc_object)
    except (ValueError, UnicodeError, TypeError):
        return None, "unparseable response"
    if not isinstance(body, list) or not body:
        return None, "empty or malformed batch"
    return body, None


def _owner_rpc_results(body, expected):
    """Only a unique matched JSON-RPC success can testify about its requested value."""
    matched, results, reasons = {}, {}, set()
    for envelope in body:
        if (not isinstance(envelope, dict) or envelope.get("jsonrpc") != "2.0"
                or type(envelope.get("id")) is not int or envelope["id"] not in expected):
            reasons.add("invalid or unmatched envelope")
            continue
        matched.setdefault(envelope["id"], []).append(envelope)
    for identifier in expected:
        rows = matched.get(identifier, [])
        if not rows:
            reasons.add("missing response ID")
        elif len(rows) != 1:
            reasons.add("duplicate response ID")
        elif "result" not in rows[0] or "error" in rows[0]:
            reasons.add("RPC error" if "error" in rows[0] else "missing result")
        else:
            results[identifier] = rows[0]["result"]
    return results, reasons


def test_owner_power_rpc_contract():
    """Observe current code separately from historical evidence, including partial blindness."""
    print("\n[ethereum-rpc] latest public test-provider coverage; production-primary uptime unmeasured")
    calls = [{"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}]
    calls.extend({"jsonrpc": "2.0", "id": 10 + index, "method": "eth_getCode",
                  "params": [address, "latest"]}
                 for index, (_, address, _, _) in enumerate(_OWNER_RPC_CASES))
    complete, blind = False, []
    for provider, url in _OWNER_RPC_PROVIDERS:
        failures_before = len(_FAILURES)
        body, why = _owner_rpc_post(url, calls)
        if why is not None:
            blind.append(provider + ": " + why)
            print("  NOTE  %s unobserved: %s" % (provider, why))
            continue
        results, reasons = _owner_rpc_results(body, {call["id"] for call in calls})
        observed = 0
        if 1 in results:
            chain = results[1]
            ethereum = (isinstance(chain, str) and re.fullmatch(r"0x[0-9a-fA-F]+", chain) is not None
                        and int(chain, 16) == 1)
            check("%s: chain ID is Ethereum" % provider, ethereum, "wrong or malformed chain ID")
            if not ethereum:
                reasons.add("chain not validated")
            else:
                for index, (name, _address, powers, proxy) in enumerate(_OWNER_RPC_CASES):
                    if 10 + index not in results:
                        continue
                    observed += 1
                    code = results[10 + index]
                    valid = isinstance(code, str) and re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", code) is not None
                    check("%s: %s bytecode is nonempty hex" % (provider, name), valid, "invalid bytecode result")
                    if not valid:
                        continue
                    info = risk._powers_from_code(code)
                    check("%s: %s bytecode can be read" % (provider, name), info is not None,
                          "unreadable bytecode result")
                    if info is None:
                        continue
                    for power in powers:
                        check("%s: %s is seen to have: %s" % (provider, name, power),
                              power in info["powers"], "required power not found")
                    check("%s: %s proxy detection is %s" % (provider, name, proxy),
                          info["is_proxy"] is proxy, "unexpected proxy detection")
                    if name == "WETH":
                        check("%s: WETH, which has no owner, shows no powers" % provider,
                              not info["powers"], "unexpected owner power")
        else:
            reasons.add("chain not observed")
        if not reasons and observed == len(_OWNER_RPC_CASES):
            complete = True
            print("  NOTE  latest coverage supplied by %s" % provider)
            if len(_FAILURES) == failures_before:
                break
        else:
            why = ", ".join(sorted(reasons))
            blind.append(provider + ": " + why)
            print("  NOTE  %s unobserved: %s" % (provider, why))
    if not complete:
        _UNOBSERVED.append((_OWNER_RPC_SOURCE, "; ".join(blind)))


def test_honeypot_facts_a_shape_cannot_state():
    """The three assertions that are not "does this field exist".

    A generated path table says what the engine reads. It cannot say that a key must be
    *absent* -- and the absence is the original P0: isHoneypot read out of
    simulationResult, where upstream does not put it, returned None, was treated as
    False, and passed the honeypot check for every token. Nor can it state a value
    domain. Both stay hand-written, because both are genuinely facts about meaning.
    """
    print("\n[upstream] honeypot.is facts that are not field presence")
    d = fetch("honeypot.is", "https://api.honeypot.is/v2/IsHoneypot?address=%s" % WETH,
              probe="facts")
    if d is None:
        print("  BLIND honeypot.is did not answer; nothing asserted")
        return
    check("honeypotResult.isHoneypot present",
          path_exists(d, "honeypotResult", "isHoneypot"),
          "top-level keys: %s" % sorted(d.keys()))
    sim = d.get("simulationResult") or {}
    check("simulationResult does NOT have isHoneypot (wrong place reads False forever)",
          "isHoneypot" not in sim, "simulationResult keys: %s" % sorted(sim.keys()))
    risk_val = (d.get("summary") or {}).get("risk")
    check("summary.risk is one of the known values",
          risk_val in ("low", "medium", "high", "very_high", "unknown", None),
          "actual %r" % risk_val)


def test_simulator_chain_coverage():
    """The chains we believe the sell simulator covers are the ones it actually covers.

    `src/risk.py` hardcodes three, and uses that list to decide whether a 404 is a fact
    about the token or a gap in our own coverage. If honeypot.is adds a chain and the list
    does not, the engine goes on declining to check it forever and blaming its own
    coverage -- politely, and wrongly. If it drops one, the engine starts telling users a
    healthy token has no record anywhere.

    Both directions are checked. A hardcoded list that nothing compares against the world
    is a belief, not a fact.
    """
    print("\n[coverage] honeypot.is supports exactly the chains we think it does")
    import risk  # noqa: E402

    # A real, liquid token on each chain the tool advertises as a chain_hint.
    PROBE = {
        "ethereum": (1, "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"),
        "bsc": (56, "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c"),
        "base": (8453, "0x4200000000000000000000000000000000000006"),
        "arbitrum": (42161, "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"),
        "polygon": (137, "0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270"),
        "optimism": (10, "0x4200000000000000000000000000000000000006"),
        "avalanche": (43114, "0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7"),
    }

    answers = {}
    for index, (name, (cid, addr)) in enumerate(PROBE.items()):
        # Exclude observed negatives, but retain an unobserved chain as unknown.
        body = fetch("honeypot.is",
                     "https://api.honeypot.is/v2/IsHoneypot?address=%s&chainID=%d"
                     % (addr, cid), record=False, probe="chains-%02d" % (index + 1))
        if body is not None:
            answers[name] = "honeypotResult" in body
            check("%s chain response has honeypotResult" % name, answers[name],
                  "usable chain response is missing honeypotResult")
        else:
            diagnostic = next((row for row in _PROBE_DIAGNOSTICS
                if row["source"] == "honeypot.is" and row["probe"] == "chains-%02d" % (index + 1)), {})
            answers[name] = (False if any(row["reason"] == "invalid_chain"
                for row in diagnostic.get("attempts", ())) else None)
        time.sleep(2.0)

    # Only observed evidence decides support. Unknown fixed probes cannot vote false;
    # a believed name outside the fixed roster is not in this unknown subset.
    unknown = {name for name, supported in answers.items() if supported is None}
    if unknown:
        print("  BLIND chain probes: %s; support unknown, static IDs still checked"
              % ", ".join(sorted(unknown)))
    reachable = [n for n, ok in answers.items() if ok is True]
    check("at least the three we rely on answer",
          all(n in answers and answers[n] is not False for n in ("ethereum", "bsc", "base")),
          str(answers))

    believed = set(risk._SIMULATOR_CHAIN_IDS)
    actual = set(reachable)
    check("nothing we rely on has been dropped", believed <= (actual | unknown),
          "we believe %s, it answers %s" % (sorted(believed), sorted(actual)))
    check("nothing new is being refused for no reason", actual <= believed,
          "it now also answers %s -- add it to _SIMULATOR_CHAIN_IDS"
          % sorted(actual - believed))

    # The ids themselves have to be right, or we would be asking about the wrong chain.
    for name, (cid, _addr) in PROBE.items():
        if name in risk._SIMULATOR_CHAIN_IDS:
            check("%s maps to chain id %d" % (name, cid),
                  risk._SIMULATOR_CHAIN_IDS[name] == cid,
                  str(risk._SIMULATOR_CHAIN_IDS.get(name)))


def test_rugcheck_extension_inventory():
    """Every Token-2022 extension key this upstream sends is one the engine has considered.

    `src/risk.py` carries a table of seventeen extension keys, split into the ones it
    grades and the ones it names with the reason it does not. Seventeen is a count
    measured against the live API on 2026-09-20 -- the same seventeen on BERN and on
    PYUSD, unset ones as null -- and it decays: SPL keeps adding extensions to the token
    program and RugCheck passes the block straight through.

    This is the same guard, and the same two directions, as
    `test_simulator_chain_coverage` above. The first cut of the extension reader graded
    six keys of the seventeen and published `read: true` beside them, and nothing anywhere
    compared that six against what the API actually returns, so the gap was invisible from
    inside the repository -- the offline fixture had been hand-written with exactly the six
    keys the code already knew about. A hardcoded list that nothing compares against the
    world is a belief, not a fact.

    PYUSD is the sample because it populates eight of the seventeen, including the three
    with a documented abuse. A plain SPL token is no use here: it returns
    `token_extensions: null` and would assert nothing.
    """
    print("\n[coverage] RugCheck sends exactly the extension keys we have considered")
    import risk  # noqa: E402

    d = fetch("rugcheck", "https://api.rugcheck.xyz/v1/tokens/%s/report" % PYUSD,
              probe="extensions")
    if d is None:
        print("  BLIND RugCheck did not answer; nothing asserted")
        return
    te = d.get("token_extensions")
    check("a Token-2022 mint still returns a token_extensions block",
          isinstance(te, dict) and te, str(sorted(d.keys()))[:200])
    if not isinstance(te, dict) or not te:
        return

    sent = set(te)
    known = set(risk._TOKEN2022_SCORED) | set(risk._TOKEN2022_NOT_SCORED)
    check("nothing arrives that nobody here has considered", sent <= known,
          "new since 2026-09-20: %s -- score it, or name it in _TOKEN2022_NOT_SCORED "
          "with the reason" % sorted(sent - known))
    check("nothing we read has stopped being sent", known <= sent,
          "gone: %s -- the branch that reads it can no longer fire, and the table is "
          "claiming coverage of a key that is not there" % sorted(known - sent))

    # The three that decide whether a holder can get out are worth naming individually:
    # a rename of one of these is a `fatal` silently becoming unreachable.
    for key in ("nonTransferable", "defaultAccountState", "transferFeeConfig"):
        check("%s is still the key name" % key, key in sent, str(sorted(sent)))
    check("PYUSD still populates a mint close authority (the F5 sample)",
          bool(te.get("mintCloseAuthority")), str(te.get("mintCloseAuthority")))
    check("RugCheck's convenience transferFee key still disagrees with the block",
          isinstance(d.get("transferFee"), dict), str(d.get("transferFee")))

    # The fee is min(amount * bps / 10000, maximumFee) and the rating reads both halves,
    # so both halves have to keep arriving. A vanished `maximumFee` would silently put
    # every capped mint back on the uncapped sentence (F7).
    sch = [(d.get("token_extensions") or {}).get("transferFeeConfig") or {}]
    sch = [(sch[0]).get(k) for k in ("olderTransferFee", "newerTransferFee")]
    for name, entry in zip(("older", "newer"), sch):
        check("the %s fee schedule still carries both bps and maximumFee" % name,
              isinstance(entry, dict) and "transferFeeBasisPoints" in entry
              and "maximumFee" in entry, str(entry))
    check("token.supply and token.decimals are still there to scale the cap against",
          isinstance(d.get("token"), dict) and "supply" in d["token"]
          and isinstance(d["token"].get("decimals"), int),
          str(d.get("token")))


def write_baseline():
    sources, _ = measure()
    if not _COLLAPSES and not _UNOBSERVED and os.path.exists(BASELINE):
        try:
            with open(BASELINE, encoding="utf-8") as f:
                base = json.load(f)
        except (OSError, ValueError):
            print("refusing to freeze: the existing baseline cannot be read; nothing was written.")
            return 1
        if not isinstance(base, dict):
            print("refusing to freeze: the existing baseline is not a JSON object; nothing was written.")
            return 1
        _record_coverage_collapses(base, sources)
    if _COLLAPSES:
        print("refusing to freeze a baseline while coverage is collapsed:")
        for name, detail in _COLLAPSES:
            print("  %-44s %s" % (name, detail))
        print("re-freezing here records the trough as normal and blinds the rule to the")
        print("recovery; nothing was written.")
        return 1
    # A baseline is a frozen record, and freezing one from a partial run writes an outage
    # into it permanently: every path only that probe exercises drops to zero, and R1 and
    # R2 then have nothing to compare for as long as the file stands. It happened twice on
    # 2026-09-20 -- first with a reader that returned `{}` on a failed call, then again
    # with two GeckoTerminal probes throttled, which quietly put the four
    # `transactions.h24` paths back in the dark the same hour they were rescued. Refuse,
    # and say which; re-running costs two minutes.
    if _UNOBSERVED:
        by = {}
        for source, why in _UNOBSERVED:
            by.setdefault(source, []).append(why)
        print("refusing to freeze a baseline from a partial run:")
        for source in sorted(by):
            print("  %-14s %d probes did not answer: %s"
                  % (source, len(by[source]), ", ".join(sorted(set(by[source])))))
        print("re-run when the upstreams are answering; nothing was written.")
        return 1
    table = upstream_fields.build().table()
    payload = {
        "measured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "engine_paths": sum(len(v) for v in table.values()),
        "rule": {"value_band": VALUE_BAND, "min_for_share": MIN_FOR_SHARE},
        "sources": sources,
    }
    with open(BASELINE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, sort_keys=True)
        f.write("\n")
    print("wrote %s: %d paths across %d sources"
          % (BASELINE, payload["engine_paths"], len(sources)))
    return 0


def write_status(path, failures, unobserved, collapses=(), *, prior=None):
    """The one line the daily job commits, so persistent blindness cannot hide.

    Removing `continue-on-error` fixes the loud half: a contract change now fails the
    build. It does nothing for the quiet half -- an upstream that stops answering
    altogether makes this file assert nothing at all, and a suite that asserts nothing
    prints the same "all passed" as a suite that checked everything. So each daily run
    records what it managed to observe, `bench/scorecard.py` reads it, and a contract
    that has gone unobserved for days costs points in a file regenerated on every commit
    rather than expiring quietly in a CI log nobody opens.
    """
    blind = sorted(set(s for s, _ in unobserved))
    today = time.strftime("%Y-%m-%d", time.gmtime())
    collapsed = sorted(name for name, _ in collapses)
    payload = {
        "date": today,
        "status": ("red" if failures else
                   "blind" if blind else
                   "collapsed" if collapsed else "green"),
        "failures": [name for name, _ in failures],
        "unobserved_sources": blind,
        "unobserved_probes": len(unobserved),
        "collapsed_paths": collapsed,
    }
    if _PROBE_DIAGNOSTICS:
        payload["probe_diagnostics"] = _probe_diagnostic_payload()
    # The history is the point: one day's status cannot answer "has this been blind for a
    # week", and that question is the whole residual. Kept in the artifact rather than
    # derived from git log, so the guard reading it stays offline and deterministic.
    history = []
    prior = prior or path
    if os.path.exists(prior):
        try:
            with open(prior, encoding="utf-8") as f:
                history = (json.load(f) or {}).get("history") or []
        except (OSError, ValueError):
            history = []
    history = [h for h in history if h.get("date") != today]
    history.append({"date": today, "status": payload["status"],
                    "unobserved_sources": blind, "collapsed_paths": collapsed})
    payload["history"] = sorted(history, key=lambda h: h.get("date") or "")[-HISTORY_DAYS:]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, sort_keys=True)
        f.write("\n")
    print("wrote %s: %s" % (path, payload["status"]))


def main():
    if "--write" in sys.argv:
        return write_baseline()
    print("=" * 68)
    print("VetAgent upstream contract tests (live network)")
    print("=" * 68)
    # Discovered rather than listed. It named all five of its tests correctly on
    # 2026-09-10 -- and so did tests/test_backfill.py until somebody added a sixth.
    for _, fn in sorted((k, v) for k, v in globals().items()
                        if k.startswith("test_")):
        fn()
    print("\n" + "=" * 68)
    print("%d passed, %d failed, %d probes unobserved, %d paths collapsed"
          % (_PASSED, len(_FAILURES), len(_UNOBSERVED), len(_COLLAPSES)))

    if _COLLAPSES:
        print("")
        print("Coverage collapsed on %d path(s). Recorded, not failed: this upstream's"
              % len(_COLLAPSES))
        print("holder fields swing between all and nothing over hours, and one sample")
        print("cannot tell a trough from a removal. It fails after %d recorded days"
              % MAX_COLLAPSE_DAYS)
        print("(tests/test_upstream_contract_is_observed.py).")
        for name, detail in _COLLAPSES:
            print("  - %-44s %s" % (name, detail))

    if _UNOBSERVED:
        # Said out loud, always. A run that could not look is not a run that found
        # nothing, and the count is the difference between the two.
        by_source = {}
        for source, why in _UNOBSERVED:
            by_source.setdefault(source, []).append(why)
        print("\nCould not observe (a third party did not answer; not a contract change):")
        for source in sorted(by_source):
            whys = by_source[source]
            print("  - %-14s %d probes: %s" % (source, len(whys),
                                               ", ".join(sorted(set(whys)))))

    for i, arg in enumerate(sys.argv):
        if arg == "--status-json" and i + 1 < len(sys.argv):
            prior = sys.argv[sys.argv.index("--prior-status") + 1] if "--prior-status" in sys.argv else None
            write_status(sys.argv[i + 1], _FAILURES, _UNOBSERVED, _COLLAPSES, prior=prior)

    _print_probe_diagnostics()

    if _FAILURES:
        print("\nFailures (upstream may have changed a field; risk.py has to change too):")
        for name, detail in _FAILURES:
            print("  - %s  %s" % (name, detail))
        return 1
    print("all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
