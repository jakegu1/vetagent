"""Every number a stranger can read is either guarded, or exempt for a stated reason.

W21. `publish_numbers.py` checks that guarded numbers still *match*. It never checked that
the guard *covers* anything, so the coverage was whatever somebody remembered to add. Two
consequences, both found by mutating all 87 percentages on the live surfaces one at a time
and seeing which survived:

**Five outward surfaces were never scanned at all.** `LIVE_CLAIM_FILES` was the six files
that existed the day the guard was written. R19 created an app-store submission, a plugin
README, a plugin skill and an install guide, and the guard did not know they existed. A
file list frozen on its authoring day stops covering the project the moment it grows.

**Every number inside a markdown blockquote was silently unguarded**, because the
blockquote marker `>` is indistinguishable from a "greater than" and the guard skips
comparisons on purpose. A quoted percentage must remain visible to the guard.
Mutate real figures only in an isolated copy of the publication inputs.

Run: python tests/test_number_coverage.py
"""

import io
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))

import publish_numbers as pn  # noqa: E402

_PASSED = 0
_FAILURES = []


def check(name, ok, detail=""):
    global _PASSED
    if ok:
        _PASSED += 1
        print("  PASS  %s" % name)
    else:
        _FAILURES.append((name, detail))
        print("  FAIL  %s  %s" % (name, detail))


def test_private_draft_is_outside_publication():
    retired = "docs/EXPERIMENT_C.md"
    tracked = subprocess.check_output(["git", "ls-files", "--", retired], cwd=ROOT)
    check("the retired draft is untracked and protected against accidental staging",
          not tracked and subprocess.run(["git", "check-ignore", "--no-index", "-q", retired],
                                         cwd=ROOT).returncode == 0)
    check("no publication reader or writer needs the draft",
          retired not in {path for path, _, _ in pn.TARGETS}
          and retired not in set(pn.LIVE_CLAIM_FILES + pn.FROZEN_LOG_FILES + pn.GENERATED_FILES)
          and all(path != retired for path, _ in pn._EXEMPT_LINES))
    check("number publication has no product score input", "maturity" not in pn.figures())


def test_every_outward_surface_is_scanned():
    """A file a stranger reads our numbers from must be in the scanned list."""
    print("\n[W21] every surface a stranger reads is scanned")
    # Three ways a number can be covered, and the test accepts all three: a TARGETS
    # regex on a live surface, a frozen log that records what was believed at a date, or
    # generation plus a regeneration check. What it refuses is a fourth: nothing.
    scanned = (set(pn.LIVE_CLAIM_FILES) | set(pn.FROZEN_LOG_FILES)
               | set(pn.GENERATED_FILES))

    # Anything tracked, human-readable, and carrying a percentage is a surface.
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                         encoding="utf-8", errors="replace").stdout
    unscanned = []
    for rel in out.splitlines():
        if not rel.endswith((".md", ".html")) or rel in scanned:
            continue
        if rel.startswith(("bench/snapshots/", "bench/results")):
            continue          # generated data, not prose a reader meets
        path = os.path.join(ROOT, rel)
        try:
            text = io.open(path, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if re.search(r"\d+(?:\.\d+)?%", text):
            unscanned.append(rel)

    check("no tracked prose surface carries a percentage unscanned", not unscanned,
          "add to LIVE_CLAIM_FILES or FROZEN_LOG_FILES: %s" % ", ".join(unscanned))


def test_no_exemption_list_is_defined_and_never_used():
    """An exemption nobody consults reads exactly like an exemption that works.

    `_EXEMPT_CONTEXT` sat in bench/publish_numbers.py with eight reasoned entries and a
    comment about how honest an exemption list with reasons is, and nothing anywhere called
    it. `_EXEMPT_LINES` had superseded it and the loser stayed. One of its entries was a
    stale owner-power recall figure, so a reader checking why that number was allowed found
    a deliberate-looking answer from a guard that did not run.

    Same shape as the four hand-maintained test runners that were silently skipping tests,
    and as the counting rule that was committed, described as the instrument, and never
    called. So: any module-level name in publish_numbers.py that looks like an exemption or
    a target list must appear somewhere other than its own definition.
    """
    print(chr(10) + "[W21] every exemption list is actually consulted")
    src = io.open(os.path.join(ROOT, "bench", "publish_numbers.py"),
                  encoding="utf-8").read()
    names = re.findall(r"^([A-Z_]*(?:EXEMPT|TARGET|CLAIM|RETRACT)[A-Z_]*)\s*=", src, re.M)
    check("exemption-shaped names were found", len(names) >= 3, str(names))
    for name in sorted(set(names)):
        uses = len(re.findall(r"\b%s\b" % re.escape(name), src)) - 1
        check("%s is used %d time(s) after being defined" % (name, uses), uses >= 1,
              "defined and never referenced -- wire it up or delete it")


def test_a_blockquote_does_not_hide_a_number():
    """`> 4.3%` is a quoted measurement; `>90%` is an aim. The guard must tell them apart."""
    print("\n[W21] a markdown blockquote is not a comparison operator")
    src = io.open(os.path.join(ROOT, "bench", "publish_numbers.py"),
                  encoding="utf-8").read()
    body = src.split("def unclaimed_percentages(")[-1].split("\ndef ")[0]
    check("the scan strips a leading blockquote marker before testing for an operator",
          re.search(r'sub\(r"\^\\s\*>\+\\s\*"', body) is not None,
          "without this a quoted figure can bypass the scan")


def test_technical_measurements_are_guarded_individually():
    import test_published_numbers as publication

    def mutate(tmp):
        rel = "docs/SCORECARD.md"
        path = os.path.join(tmp, rel)
        with io.open(path, encoding="utf-8") as handle:
            original = handle.read()
        status, _ = publication.run_main()
        check("the unmodified copy passes before mutation", status == 0)
        seen = set()
        for file, pattern, key in pn.TARGETS:
            if file != rel:
                continue
            match = re.search(pattern, original)
            if not match:
                continue  # inactive forms have separate boundary tests
            seen.add(key)
            value = "9" if match.group(1) != "9" else "8"
            with io.open(path, "w", encoding="utf-8") as handle:
                handle.write(original[:match.start(1)] + value + original[match.end(1):])
            status, _ = publication.run_main()
            check("changing %s alone fails the public check" % key, status == 1)
        pool_keys = ({"pool_match_why"} if pn.figures()["pool_match_pct"] == pn.ABSENT else
                     {"pool_match_pct", "pool_match_same", "pool_match_total", "pool_match_unverified"})
        check("rates and every field of the active pool row are exercised",
              {"fp_pct", "false_block_pct", "unknown_pct"} | pool_keys <= seen)
        with io.open(path, "w", encoding="utf-8") as handle:
            handle.write(original + "\n> 97.321% of cases.\n")
        check("a new quoted percentage fails the public check", publication.run_main()[0] == 1)
    publication.in_a_copy(mutate)


def main():
    print("=" * 68)
    print("W21: the number guard covers what a stranger actually reads")
    print("=" * 68)
    for _, fn in sorted((k, v) for k, v in globals().items() if k.startswith("test_")):
        fn()
    print("\n" + "=" * 68)
    print("%d passed, %d failed" % (_PASSED, len(_FAILURES)))
    if _FAILURES:
        print("\nFailures:")
        for name, detail in _FAILURES:
            print("  - %s  %s" % (name, detail))
        return 1
    print("All passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
