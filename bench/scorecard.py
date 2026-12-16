"""Generate the technical scorecard from offline checks and committed measurements.

    python bench/scorecard.py            # print
    python bench/scorecard.py --write    # also write docs/SCORECARD.md
"""

import argparse
import json
import os
import subprocess
import sys

# Coverage glyphs require UTF-8 on Windows as well as in CI.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):  # pragma: no cover - very old interpreters
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
RESULTS = os.path.join(HERE, "results.json")
SNAPSHOTS = os.path.join(HERE, "snapshots")
OUT_MD = os.path.join(ROOT, "docs", "SCORECARD.md")
PRODUCTION = os.path.join(HERE, "production")

UNMEASURED = "not measured"
RECALL_MIN_CASES = 20


# ---------------------------------------------------------------- gather facts

def tests_pass():
    """Run the three offline suites reported here."""
    ok, detail = True, []
    # test_http_telemetry.py joined on 2026-09-14: it is where the rate limiter and the
    # batch cap are tested. A fixed tuple, not test.yml's list -- test_published_numbers.py
    # regenerates this report, so running it from here would recurse.
    for suite in ("test_risk.py", "test_mcp.py", "test_http_telemetry.py"):
        p = os.path.join(ROOT, "tests", suite)
        if not os.path.exists(p):
            return False, ["%s missing" % suite]
        r = subprocess.run([sys.executable, p], capture_output=True,
                           encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != 0:
            ok = False
            detail.append("%s failed" % suite)
        else:
            tail = (r.stdout or "").strip().splitlines()[-2:]
            detail.append("%s %s" % (suite, " ".join(t.strip() for t in tail)[:40]))
    return ok, detail


def benchmark_facts():
    if not os.path.exists(RESULTS):
        return {}
    with open(RESULTS, encoding="utf-8") as f:
        r = json.load(f)
    from run_benchmark import outcome_pool_counts
    rows = r["rows"]
    good = ((r.get("outcome") or {}).get("full") or {}).get("good") or {}
    bad = ((r.get("outcome") or {}).get("full") or {}).get("bad") or {}
    return {
        "n": r.get("n_evaluated"),
        "pool_counts": outcome_pool_counts(rows),
        "chains": sorted({row["chain"] for row in rows}),
        "healthy": good.get("n"),
        "false_positive": good.get("high"),
        "false_block": r.get("false_block") or {},
        "unknown_rate": (r.get("overall") or {}).get("unknown_rate"),
        "dead_cohort": bad.get("n") or 0,
        "recall_measurable": (bad.get("n") or 0) >= RECALL_MIN_CASES,
    }


def newest_snapshot_date():
    """The date of the newest archive file -- the clock production artifacts are judged by.

    Use the archive clock so a report is reproducible between measurements.
    """
    if not os.path.isdir(SNAPSHOTS):
        return None
    dates = sorted(f[len("pools-"):-len(".ndjson")] for f in os.listdir(SNAPSHOTS)
                   if f.startswith("pools-") and f.endswith(".ndjson"))
    return dates[-1] if dates else None


# How old a committed production artifact may be, in days before the newest snapshot, and
# still count. Pre-registered with the items that read it (2026-09-14): a production figure
# nobody refreshed is not a measurement of production.
PRODUCTION_MAX_AGE_DAYS = 7
PRODUCTION_MIN_ROWS = 100


def _production_artifact(name, date_field):
    """(data, why_not) for bench/production/<name>. Never calls a network: the report is
    regenerated inside a test, so it reads only what was committed."""
    import datetime
    path = os.path.join(PRODUCTION, name)
    if not os.path.exists(path):
        return None, "no bench/production/%s yet" % name
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None, "bench/production/%s unreadable" % name
    newest = newest_snapshot_date()
    stamp = str(data.get(date_field) or "")[:10]
    try:
        age = (datetime.date.fromisoformat(newest) - datetime.date.fromisoformat(stamp)).days
    except (TypeError, ValueError):
        return None, "bench/production/%s has no usable %s" % (name, date_field)
    if age > PRODUCTION_MAX_AGE_DAYS:
        return None, "bench/production/%s is %d days older than the archive" % (name, age)
    return data, None


def production_verdicts():
    """(verdicts, n, why_not) for the production unknown-rate item.

    `verdicts` is bench/production/verdicts.json when it is fresh (_production_artifact) and
    holds at least PRODUCTION_MIN_ROWS answers; otherwise None, and `why_not` is what the row
    prints inside "not measured (...)". `n` is the answers it holds, or 0 when it is absent,
    unreadable, undated or stale.

    A function, not a block inside score(), so that bench/publish_numbers.py asks this rule
    instead of keeping its own: it guards the row, and knowing only the figure, it went red
    on every CI run from 2026-09-22 while the window sat below the floor.
    """
    verdicts, why = _production_artifact("verdicts.json", "window_end")
    counts = (verdicts or {}).get("counts") or {}
    n = sum(int(counts.get(k, 0)) for k in ("low", "medium", "high", "unknown"))
    if verdicts is not None and n < PRODUCTION_MIN_ROWS:
        verdicts, why = None, "%d answers in the window, need %d" % (n, PRODUCTION_MIN_ROWS)
    return verdicts, n, why


def snapshot_days():
    if not os.path.isdir(SNAPSHOTS):
        return 0
    return len([f for f in os.listdir(SNAPSHOTS)
                if f.startswith("pools-") and f.endswith(".ndjson")])


# Chains the product advertises as valid `chain_hint` values, in the order /api lists
# them. This is the second axis of the coverage table below, and it exists because the
# first version of that table had only one: rows like "sellability simulation (honeypot,
# EVM)" carried a `True` while the simulator reached three of these eight chains. The
# comment two lines under it said so -- "The simulator covers ethereum, bsc and base" --
# and the row was marked covered anyway. Four advertised chains had nothing testing
# whether a holder can sell, and the scorecard called the dimension done.
#
# Advertised, not supported: a chain earns a column here by being offered to a caller,
# never by being covered. That is the whole point of the axis -- if the list shrank to
# what we cover, the table would score 100% by definition and say nothing.
ADVERTISED_CHAINS = ("ethereum", "bsc", "base", "arbitrum", "polygon",
                     "optimism", "avalanche", "solana")
_EVM = tuple(c for c in ADVERTISED_CHAINS if c != "solana")


# Risk dimensions we know matter, as (dimension, applies on, covered on).
# An empty applicable cell denotes an open coverage gap.
#
#   applies on  = the advertised chains where the dimension is a real question. A chain
#                 outside it is `n/a` and leaves the denominator, on the same rule that
#                 governs a rejected row: measured inapplicable, never "we skipped it".
#   covered on  = the subset we actually check. Everything in `applies on` and not in
#                 `covered on` is an open gap, and `tests/test_coverage_matrix.py` runs a
#                 real token on that chain to check the engine agrees.
#   applies on = None means the dimension itself was measured and rejected (see LP lock
#                 / burn). Excluded from the denominator either way.
#
# This is a **claim**, maintained by hand, and it is deliberately not derived from
# `src/risk.py`: the matrix test compares it against what the engine does, and a claim
# generated from the thing it is checking would agree with it always and mean nothing.
RISK_VECTORS = [
    # The sell simulator answers for three of the eight chains we advertise and HTTP 400
    # "Invalid chain" for the rest (`risk._SIMULATOR_CHAIN_IDS`, verified against the API
    # 2026-09-06). On the other five nothing tests whether a holder can sell.
    ("sellability simulation", ADVERTISED_CHAINS, ("ethereum", "bsc", "base")),
    # honeypot.is reports the three taxes from the same simulation, so they reach exactly
    # as far. Solana's Token-2022 transfer fee is read from RugCheck and is a transfer
    # tax in the same sense -- E25/E26 -- so it counts here.
    ("buy / sell / transfer tax", ADVERTISED_CHAINS,
     ("ethereum", "bsc", "base", "solana")),
    # DexScreener and GeckoTerminal cover all eight, and `_ANCHORS` has an entry for each,
    # so depth is counted in independently priced reserves everywhere we advertise.
    ("liquidity depth", ADVERTISED_CHAINS, ADVERTISED_CHAINS),
    ("pair age", ADVERTISED_CHAINS, ADVERTISED_CHAINS),
    # Whether the source is published is an EVM question; a Solana mint has no verified
    # source in this sense, and RugCheck reports none. Read from honeypot.is's
    # `contractCode`, so it stops where the simulator stops.
    ("contract source published", _EVM, ("ethereum", "bsc", "base")),
    # honeypot.is `summary.risk` on its three, RugCheck's score on Solana.
    ("upstream aggregator verdict", ADVERTISED_CHAINS,
     ("ethereum", "bsc", "base", "solana")),
    # Covered nowhere, for two different reasons that used to be two rows. On EVM it needs
    # GoPlus, the held-out oracle (DECISIONS B2).
    #
    # On Solana the reason stated here was wrong, and the row was right anyway. It read
    # "the upstream stopped feeding it", from four live mints on 2026-09-19 that all
    # returned topHolders: null. Re-measured 2026-09-20 over 64 mints x 8 sweeps, 109
    # minutes, 576 requests and zero non-200: RugCheck sends a holder list for 24 of 64 --
    # 14 of 18 established mints, 10 of 20 trending, and 0 of 26 it had just detected --
    # in every sweep, with no mint changing state over those 109 minutes. Twelve hours
    # later the same day it read 0 of 16 -- still all HTTP 200 -- so the level moves too,
    # and "the upstream stopped feeding it" was wrong about the mechanism rather than
    # about the moment. Coverage is per-mint at an instant and oscillates underneath
    # (DECISIONS E31).
    #
    # The row stays empty, because a dimension that answers for some tokens and not others
    # is not one this product can advertise, and the chains column is what the public
    # surfaces are checked against by `test_no_surface_claims_a_dimension_on_a_chain_we_do
    # _not_cover`. Marking Solana covered would license a claim that is false for 40 of 64
    # mints and for every mint younger than about an hour -- which is exactly the token an
    # agent is most likely to be asking about. Conservative in the same direction, on a
    # premise that is now measured instead of inferred: 37.5% is not 0%, and the honest
    # word for it is intermittent, not gone.
    ("holder concentration", ADVERTISED_CHAINS, ()),
    # A Solana concept. The EVM equivalent -- owner powers in the bytecode -- is disclosed
    # and never scored, and is not a row here; it is advertised on /api as its own line and
    # is a gap in this table rather than in the product. Noted, not fixed, in this pass.
    ("mint / freeze authority", ("solana",), ("solana",)),
    # None = measured, and rejected on the evidence. Not counted either way: scoring it
    # as "missing" would keep rewarding someone for building it, and scoring it as
    # "covered" would reward not building it. Both are wrong; the honest answer is that
    # this dimension turned out not to be one.
    #
    # Measured 2026-09-05 over 74 V2 pairs (totalSupply and the two burn sinks, read
    # straight off the pair): "LP is fully pullable" catches 4 of 8 confirmed-bad tokens
    # and fires on 22 of 38 confirmed-good ones. It discriminates worse than chance,
    # because most legitimate projects never burn LP -- they keep it to manage liquidity.
    # And burning does not imply safe: 4 of the 8 bad tokens had burned 95%+.
    # Building it would have added false positives and called it coverage.
    ("LP lock / burn", None, None),
    # Shipped 2026-09-05, same-chain only: a cross-chain rival cannot be verified and can
    # be manufactured by an attacker. Runs off the DexScreener search, so it reaches every
    # advertised chain.
    ("same-name token impersonation", ADVERTISED_CHAINS, ADVERTISED_CHAINS),
    ("deployer history", ADVERTISED_CHAINS, ()),
]


def coverage_cells():
    """(covered, applicable, rejected dimension names) counted in chain x dimension cells.

    Counted per cell rather than per row because a row was the unit that let four chains
    hide inside one `True`.
    """
    covered = applicable = 0
    rejected = []
    for name, applies, on in RISK_VECTORS:
        if applies is None:
            rejected.append(name)
            continue
        applicable += len(applies)
        covered += len([c for c in on if c in applies])
    return covered, applicable, rejected


def _guard_observations():
    probe, why = _production_artifact("guards-probe.json", "probed_at")
    flood = (probe or {}).get("flood") or {}
    cap = (probe or {}).get("batch_cap") or {}
    if not (flood.get("ran") or cap.get("ran")):
        return "%s (%s)" % (UNMEASURED, why or "the probe did not run")
    limiter = batch = UNMEASURED
    if flood.get("ran"):
        if flood.get("calls_until_429"):
            limiter = "429 after %s calls" % flood["calls_until_429"]
        elif flood.get("calls"):
            limiter = "no 429 in %s calls" % flood["calls"]
    if cap.get("ran") and cap.get("http_status") is not None:
        batch = "%s messages returned HTTP %s" % (cap.get("messages", "?"), cap["http_status"])
    return "Limiter %s · batch %s · probe checkout %s on %s" % (
        limiter, batch, str(probe.get("checked_out_sha") or "?")[:7], str(probe["probed_at"])[:10])


def score():
    """Collect observations without combining unrelated units."""
    passed, details = tests_pass()
    facts = benchmark_facts()
    fp = facts.get("false_positive")
    fb = facts.get("false_block") or {}
    unknown = facts.get("unknown_rate")
    same, different, unverified = facts.get("pool_counts", (0, 0, 0))
    paired = same + different
    pool_match = ("%.0f%% (%d of %d), %d unverified" % (100.0 * same / paired, same, paired, unverified)
                  if paired else UNMEASURED + " (no verified pairs)")
    verdicts, n, why = production_verdicts()
    production = "%s (%s)" % (UNMEASURED, why)
    if verdicts is not None:
        production = "%.1f%% of %d, %s to %s" % (
            int(verdicts["counts"].get("unknown", 0)) / float(n) * 100, n,
            verdicts.get("window_start", "?")[:10], verdicts["window_end"][:10])
    covered, applicable, _ = coverage_cells()
    newest = newest_snapshot_date()
    items = [
        ("Offline", "selected test suites", ("Passed" if passed else "Failed") + " · " + " · ".join(details)),
        ("Benchmark", "false positive rate (healthy rated high)",
         "%.1f%% of %s" % (fp * 100, facts["healthy"]) if fp is not None else UNMEASURED),
        ("Benchmark", "false-block rate (liquid healthy rated medium or high)",
         "%.1f%% (%d of %d)" % (fb["rate"] * 100, fb["blocked"], fb["n"])
         if fb.get("rate") is not None else UNMEASURED),
        ("Benchmark", "unknown rate (benchmark, cached upstreams)",
         "%.1f%% of %s" % (unknown * 100, facts["n"]) if unknown is not None else UNMEASURED),
        ("Benchmark", "dead cohort for recall",
         "%s cases (minimum %d, %s)" % (facts["dead_cohort"], RECALL_MIN_CASES,
                                        "met" if facts["recall_measurable"] else "below minimum")
         if facts else UNMEASURED),
        ("Benchmark", "pool identity match", pool_match),
        ("Production", "unknown rate (production, served answers)", production),
        ("Production", "production guards observed live", _guard_observations()),
        ("Archive", "dates with pool files", "%d through %s" % (snapshot_days(), newest)
         if newest else UNMEASURED),
        ("Coverage", "checks by advertised chain", "%d / %d applicable cells" % (covered, applicable)),
    ]
    return items, facts


def render(items, facts):
    lines = [
        "# Technical scorecard\n",
        "Regenerate with `python bench/scorecard.py --write`. See the [technical decisions](DECISIONS.md).\n",
        "## Measurements\n",
        "| Source | Measure | Evidence |",
        "|---|---|---|",
    ]
    lines.extend("| %s | %s | %s |" % row for row in items)
    lines.extend([
        "\n## How to read the evidence\n",
        "- The [benchmark](../bench/results.md) uses cached responses. The [benchmark rows](../bench/results.json) "
        "cover %s.%s" % (", ".join(facts.get("chains", [])) or "no measured chains",
                         " This EVM-only sample cannot establish a Solana error rate."
                         if facts and facts["chains"] and set(facts["chains"]) <= set(_EVM) else ""),
        "- Read recall alongside unknowns and the contract-only comparison in the benchmark. "
        "Pool identity compares the labelled pool with the assessed pool on the same chain. "
        "Different chains count as mismatches. Rows missing either verified identity leave the denominator.",
        "- The [production window](../bench/production/verdicts.json) counts served assessments across risk levels. "
        "A rate requires at least %d answers. The window end and the [guard probe](../bench/production/guards-probe.json) "
        "must each be at most %d days behind the latest [pool archive](../bench/snapshots/) date. "
        "A file date does not establish uninterrupted collection." % (PRODUCTION_MIN_ROWS, PRODUCTION_MAX_AGE_DAYS),
        "- The guard probe records the first HTTP 429 and the response to an oversized batch "
        "(expected HTTP 400). The [offline suites](../tests/) check behavior separately.",
        "\n## Risk dimension coverage\n",
        "Each column is an advertised chain. [Coverage tests](../tests/test_coverage_matrix.py) "
        "check the engine against the [declared matrix](../bench/scorecard.py).\n",
    ])
    abbreviations = {"ethereum": "eth", "avalanche": "avax", "optimism": "op",
                     "arbitrum": "arb", "polygon": "poly", "solana": "sol"}
    lines.append("| Dimension | %s |" % " | ".join(abbreviations.get(c, c) for c in ADVERTISED_CHAINS))
    lines.append("|---|%s" % ("---|" * len(ADVERTISED_CHAINS)))
    for name, applies, on in RISK_VECTORS:
        row = ["➖" if not applies or chain not in applies else "✅" if chain in on else "⬜"
               for chain in ADVERTISED_CHAINS]
        lines.append("| %s | %s |" % (name, " | ".join(row)))
    lines.append("\n✅ covered · ⬜ uncovered · ➖ inapplicable or excluded after measurement. "
                 "Only applicable cells enter the coverage denominator.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    report = render(*score())
    print(report, end="")
    if args.write:
        os.makedirs(os.path.dirname(OUT_MD), exist_ok=True)
        with open(OUT_MD, "w", encoding="utf-8") as f:
            f.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
