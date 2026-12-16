"""test_scorecard_production.py -- the two measurements only production can answer.

On 2026-09-14 every test was green while the live service served 313 calls past a rate
limiter that never limited, and the benchmark's unknown rate (cached upstreams) was half
what a live hour measured. The scorecard gained two items that read committed artifacts
written by .github/workflows/production.yml. Their rules were fixed before any artifact
existed, and these checks pin them so a first unwelcome reading cannot quietly move them:

- missing artifacts, old observations and insufficient samples stay unmeasured
- the report distinguishes a failed probe from one that did not run
- the production rate uses the actual denominator and the recorded window.

Run:  python tests/test_scorecard_production.py
"""

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "bench"))

import scorecard  # noqa: E402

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


def _items_with(artifacts, newest="2026-09-20"):
    """Render with a fake production directory and a fake newest snapshot date."""
    tmp = tempfile.mkdtemp()
    try:
        for name, data in artifacts.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                json.dump(data, f)
        saved = (scorecard.PRODUCTION, scorecard.newest_snapshot_date, scorecard.tests_pass)
        scorecard.PRODUCTION = tmp
        scorecard.newest_snapshot_date = lambda: newest
        scorecard.tests_pass = lambda: (True, ["stubbed"])
        try:
            items, _ = scorecard.score()
        finally:
            scorecard.PRODUCTION, scorecard.newest_snapshot_date, scorecard.tests_pass = saved
        return {name: note for _source, name, note in items}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


UNKNOWN = "unknown rate (production, served answers)"
GUARDS = "production guards observed live"


def verdicts(unknown, total, end="2026-09-19T06:40:00Z"):
    rest = total - unknown
    return {"window_start": "2026-09-12T06:40:00Z", "window_end": end,
            "counts": {"low": rest, "medium": 0, "high": 0, "unknown": unknown}}


def guards(calls_until_429=64, status=400, at="2026-09-19T06:40:00Z"):
    return {"probed_at": at, "flood": {"ran": True, "calls": calls_until_429 or 75,
                                       "calls_until_429": calls_until_429},
            "batch_cap": {"ran": True, "messages": 11, "http_status": status}}


def test_public_scorecard_only_reports_technical_evidence():
    from unittest.mock import patch

    with patch.object(scorecard, "tests_pass", return_value=(True, ["stubbed"])):
        report = scorecard.render(*scorecard.score())
    check("only technical evidence is generated",
          all(term not in report.lower() for term in
              ("maturity", "distribution channels", "| distribution |", "demand", "paying",
               "trial intent", "## total", "| score |")))
    check("no listing inventory or points calculator remains in the generator",
          not any(hasattr(scorecard, name) for name in ("CHANNELS", "totals", "band")))
    check("the report links the measurements, the method and the independent coverage checks",
          all(ref in report for ref in ("../bench/results.md", "../bench/production/verdicts.json",
                                        "../bench/production/guards-probe.json", "../bench/snapshots/",
                                        "../tests/test_coverage_matrix.py", "DECISIONS.md")))
    same, different, unverified = scorecard.benchmark_facts()["pool_counts"]
    pool_detail = ("(%d of %d), %d unverified" % (same, same + different, unverified)
                   if same + different else "not measured (no verified pairs)")
    check("pool comparison discloses its denominator or the missing evidence",
          "pool identity match" in report and pool_detail in report)
    check("the benchmark states its Solana limit separately from production",
          "EVM-only" in report and "Solana" in report and UNKNOWN in report)


def test_absent_stale_and_thin_are_not_measured():
    print("\n[score] no artifact, an old one, or too few answers: not measured")
    it = _items_with({})
    check("no verdicts file is not measured", it[UNKNOWN].startswith("not measured ("), str(it[UNKNOWN]))
    check("no guards file is not measured", it[GUARDS].startswith("not measured ("), str(it[GUARDS]))
    it = _items_with({"verdicts.json": verdicts(10, 500, end="2026-09-01T00:00:00Z"),
                      "guards-probe.json": guards(at="2026-09-01T00:00:00Z")})
    check("a verdict count older than 7 days is not measured", it[UNKNOWN].startswith("not measured ("),
          str(it[UNKNOWN]))
    check("a guard probe older than 7 days is not measured", it[GUARDS].startswith("not measured ("),
          str(it[GUARDS]))
    it = _items_with({"verdicts.json": verdicts(0, 99)})
    check("99 answers is not a production figure", it[UNKNOWN].startswith("not measured ("), str(it[UNKNOWN]))


def test_production_unknown_reports_the_measured_rate():
    for unknown, total, want in ((0, 200, "0.0"), (19, 200, "9.5"), (50, 200, "25.0"), (60, 200, "30.0")):
        it = _items_with({"verdicts.json": verdicts(unknown, total)})
        check("%d of %d retains the rate and dates" % (unknown, total),
              it[UNKNOWN] == "%s%% of %d, 2026-09-12 to 2026-09-19" % (want, total), it[UNKNOWN])


def test_probe_checkout_is_not_the_deployed_revision():
    probe = dict(guards(), checked_out_sha="abcdef1234567890")
    note = _items_with({"guards-probe.json": probe})[GUARDS]
    check("the probe identifies only its own checkout",
          "probe checkout abcdef1 on 2026-09-19" in note and "service" not in note, note)


def test_guard_failures_and_missing_probes_remain_distinct():
    for calls, status in ((64, 400), (None, 400), (None, 200)):
        note = _items_with({"guards-probe.json": guards(calls, status)})[GUARDS]
        check("show the observed limiter and batch responses",
              ("429 after 64 calls" if calls else "no 429 in 75 calls") in note
              and "11 messages returned HTTP %s" % status in note, note)
    probe = guards()
    probe["flood"] = {"ran": False}
    note = _items_with({"guards-probe.json": probe})[GUARDS]
    check("a skipped limiter probe does not claim an observed failure",
          "Limiter not measured" in note and "429" not in note and "HTTP 400" in note)
    probe["batch_cap"] = {"ran": False}
    note = _items_with({"guards-probe.json": probe})[GUARDS]
    check("neither probe ran", note == "not measured (the probe did not run)")


def test_an_open_dimension_is_stated_as_open():
    """The gaps have to be said out loud, not merely left unclaimed.

    The over-claiming half of this test is gone: it was a list of seven exact sentences,
    it could not see README.md:92 saying "holder concentration" in different words, and it
    had no entry at all for the EVM half of that dimension. It is replaced by a rule in
    tests/test_advertised_coverage.py -- every capability noun maps to a RISK_VECTORS row,
    and an unqualified one claims every advertised chain.

    What a rule cannot do is notice silence. Deleting a false claim and saying nothing is
    also a way to mislead, and it is the cheaper way out of a failing guard, so the
    disclosures stay pinned here by hand.
    """
    print("\n[coverage] the open gaps are stated where a reader looks for them")
    for rel, needle in (("src/landing.html", "does not test sellability on\n  Solana"),
                        ("src/entry.py", "Does not test sellability on\nSolana"),
                        ("docs/SCORECARD.md",
                         "| sellability simulation | \u2705 | \u2705 | \u2705 | \u2b1c")):
        text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
        check("%s says the Solana sell test is an open gap" % rel, needle in text, needle)

    # Solana was named on both pages while the four EVM chains the simulator never reached
    # were not, which is the same omission the scorecard row made: a gap disclosed for the
    # chain someone happened to be thinking about reads as a complete list of the gaps.
    for rel in ("src/landing.html", "src/entry.py"):
        text = " ".join(open(os.path.join(ROOT, rel), encoding="utf-8").read().split())
        for chain in ("polygon", "arbitrum", "optimism", "avalanche"):
            check("%s names %s among the chains with no sell test" % (rel, chain),
                  chain in text.lower(), "the sell simulator does not reach it either")


def main():
    print("=" * 68)
    print("Scorecard: what only production can answer")
    print("=" * 68)
    for _, fn in sorted((k, v) for k, v in globals().items() if k.startswith("test_")):
        fn()
    print("\n%d passed, %d failed" % (_PASSED, len(_FAILURES)))
    return 1 if _FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
