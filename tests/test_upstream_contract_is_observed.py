"""test_upstream_contract_is_observed.py — the contract monitor is still monitoring.

DECISIONS E30, second half.

Removing `continue-on-error` from the `upstream-contract` job fixes the loud failure: a
field that changes shape now fails the build. It does nothing at all for the quiet one.
`tests/test_upstream_contract.py` asserts against bodies that arrived, and when a third
party stops answering it says so and asserts nothing -- correctly, because a body that
never came cannot testify. But a suite that asserted nothing still prints "all passed",
and a green tick means "we checked" to everyone who reads it. Blindness that lasts is
indistinguishable, from the outside, from health.

That is the same error this repository keeps writing down and keeps rewriting: an
observed absence and an unobserved dimension wearing each other's clothes (E11), a failed
page fetch and an exhausted listing taking the same `break`, a telemetry field where
"we could not ask" and "there is no record" collapsed into one boolean. Here it would be
"upstream was down for a week" collapsing into "the contract is fine".

So `production.yml` records what each daily run managed to observe into
`bench/production/upstream_contract.json`, and this reads it. One bad day for a third
party is not actionable and does not fail. A week of them is not weather -- it is an
endpoint that moved, an auth requirement that appeared, or a probe of ours that broke,
and all three are ours to fix.

Offline: it reads a committed artifact and calls nothing.

Run:  python tests/test_upstream_contract_is_observed.py
"""

import contextlib
import datetime
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATUS = os.path.join(ROOT, "bench", "production", "upstream_contract.json")
DECISIONS = os.path.join(ROOT, "docs", "DECISIONS.md")

# The first record has a due date, pre-registered on 2026-09-21 while no record existed yet
# (DECISIONS E30). Until then a missing record was a NOTE with no end: "production.yml
# writes it on its next run" is also exactly what this guard would print for ever if that
# step never wrote anything, so the instrument built to catch lasting blindness had a
# failure mode identical to having only just started. E11, on the guard itself.
#
# Not a new tolerance. The writer went live with bea8520 on 2026-09-20, and a record that
# never started is at least as stale as one that stopped -- which MAX_RECORD_AGE_DAYS below
# already bounds at eight days. From the day after this date, no record is red.
FIRST_RECORD_DUE = datetime.date(2026, 9, 28)

# Pre-registered, before the first artifact existed, and deliberately generous. honeypot.is
# answered 400 to four consecutive probes on 2026-09-20 and 200 to the same URLs ninety
# seconds later; a threshold tight enough to catch that would fail on weather and get this
# file switched off, which is the failure mode E30 exists to end.
MAX_BLIND_DAYS = 5
# The record itself can stop. A daily job that silently stopped running leaves a file that
# looks green forever, which is the same bug one level up again.
MAX_RECORD_AGE_DAYS = 8
# And the same shape for a coverage collapse. `test_upstream_contract.py` records rather
# than fails when a path's share falls off a cliff, because on 2026-09-20 RugCheck served
# HTTP 200 for all 16 probe mints and a holder list for none of them -- 0 of 16 against 12
# of 16 the same morning, BONK included, which had carried 2,069,663 holders in nine
# consecutive sweeps twelve hours earlier. Nothing had changed shape. One sample cannot
# tell a trough from a removal; five days of trough is not weather.
MAX_COLLAPSE_DAYS = 5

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


# What `_load` returns for a record that exists and cannot be read.
_UNREADABLE = object()


def _load():
    """The record; None when there is no file; `_UNREADABLE` when there is one we cannot read.

    Those are different facts and they used to be one None, so a truncated or conflicted
    record read as "no record yet" -- the absence of a file impersonated by a file we
    failed to read.
    """
    if not os.path.exists(STATUS):
        return None
    try:
        with open(STATUS, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return _UNREADABLE
    return data if isinstance(data, dict) else _UNREADABLE


def _today():
    """The UTC date every rule here is judged against.

    One function, so a deadline can be watched failing before it arrives rather than
    trusted until it does (`test_a_record_that_never_arrives_goes_red_after_its_due_date`).
    """
    return datetime.datetime.now(datetime.timezone.utc).date()


def _days_since(stamp):
    try:
        then = datetime.date.fromisoformat(str(stamp)[:10])
    except (TypeError, ValueError):
        return None
    return (_today() - then).days


def test_the_contract_monitor_has_a_record():
    """There is a record, and it is not stale.

    An absent artifact is not a pass. Until `production.yml` has run once this is the
    expected state, so it does not fail -- **until `FIRST_RECORD_DUE`**, and from the day
    after, it does. Without the date, "not yet" had no end, and a writer that never worked
    would have kept this at "not yet" for ever. The moment a record exists, a record that
    stops updating fails too, because a daily job that quietly stopped is exactly as blind
    as an upstream that quietly stopped.
    """
    print("\n[observed] the daily contract record exists and is current")
    data = _load()
    if data is _UNREADABLE:
        check("the record on disk can be read", False,
              "%s exists but is not a JSON object -- a truncated write or a conflicted "
              "merge, not a record still to come" % os.path.relpath(STATUS, ROOT))
        return
    if data is None:
        where = os.path.relpath(STATUS, ROOT)
        late = (_today() - FIRST_RECORD_DUE).days
        check("no %s yet, and it is not due until %s" % (where, FIRST_RECORD_DUE),
              late <= 0,
              "%d day(s) past the due date DECISIONS E30 pre-registered: the step in "
              "production.yml that writes it is not writing, and this guard has been blind "
              "since it went live" % late)
        return
    age = _days_since(data.get("date"))
    check("the record parses and carries a date", age is not None,
          "date is %r" % data.get("date"))
    if age is None:
        return
    check("the record is not stale",
          age <= MAX_RECORD_AGE_DAYS,
          "last written %d days ago (%s); the daily job may have stopped"
          % (age, data.get("date")))


def test_no_upstream_has_been_unobserved_for_a_week():
    """A run of blind days is an endpoint that moved, not weather.

    The test that matters -- `test_upstream_contract.py` -- goes quiet rather than red
    when a third party does not answer, and that is right. This is the other half of
    that bargain: the quiet is allowed to last a few days and no longer.
    """
    print("\n[observed] no upstream has gone unwatched for more than %d days"
          % MAX_BLIND_DAYS)
    data = _load()
    if data is None or data is _UNREADABLE:
        # Nothing to judge here; the record check above says which of the two it is.
        print("  NOTE  no readable record; nothing to judge")
        return
    history = [h for h in (data.get("history") or []) if isinstance(h, dict)]
    history.sort(key=lambda h: h.get("date") or "")
    check("the record keeps a history to judge", bool(history),
          "no history entries; --status-json may be writing the short form")
    if not history:
        return

    # Per source, because "something was observed" is not the claim. honeypot.is being
    # up for a week while RugCheck was down the whole time is precisely the case a
    # whole-run status would call healthy, and RugCheck is the only source on Solana.
    sources = sorted({s for h in history for s in (h.get("unobserved_sources") or [])})
    for source in sources:
        run = 0
        for h in reversed(history):
            if source in (h.get("unobserved_sources") or []):
                run += 1
            else:
                break
        check("%s has been observed within the last %d recorded days"
              % (source, MAX_BLIND_DAYS),
              run <= MAX_BLIND_DAYS,
              "unobserved on the last %d recorded days -- the endpoint moved, an auth "
              "requirement appeared, or our probe broke; all three are ours" % run)

    # The same rule for a collapsed coverage share, per path, for the same reason: the
    # share rule cannot fail on sight without dying of ordinary upstream weather, so its
    # alarm lives here instead, on the one thing weather does not do -- persist.
    paths = sorted({p for h in history for p in (h.get("collapsed_paths") or [])})
    for path in paths:
        run = 0
        for h in reversed(history):
            if path in (h.get("collapsed_paths") or []):
                run += 1
            else:
                break
        check("%s has carried its data within the last %d recorded days"
              % (path, MAX_COLLAPSE_DAYS),
              run <= MAX_COLLAPSE_DAYS,
              "collapsed on the last %d recorded days -- that is no longer a trough; the "
              "engine reads this path and it is not arriving" % run)

    # A run of contract failures is a different fault and fails on sight: `red` means
    # bodies arrived and did not match, which test.yml has already failed the build for.
    # It is reported here so a reader of the record sees both kinds in one place.
    reds = [h.get("date") for h in history if h.get("status") == "red"]
    check("the record shows no unresolved contract failure", not reds,
          "red on %s" % ", ".join(str(d) for d in reds[-5:]))


def _record_check_fails(day, status_path):
    """Run the record check as if today were `day` and the record lived at `status_path`.

    Returns (failed, what it printed). Everything it touches is put back, so the forced
    run leaves no trace in this file's own tally.
    """
    global STATUS, _today, _PASSED
    saved = STATUS, _today, list(_FAILURES), _PASSED
    out = io.StringIO()
    try:
        STATUS = status_path
        _today = lambda: day
        with contextlib.redirect_stdout(out):
            test_the_contract_monitor_has_a_record()
        failed = len(_FAILURES) > len(saved[2])
    finally:
        STATUS, _today = saved[0], saved[1]
        _FAILURES[:] = saved[2]
        _PASSED = saved[3]
    return failed, " ".join(out.getvalue().split())


def test_a_record_that_never_arrives_goes_red_after_its_due_date():
    """The due date has been watched failing, not only written down.

    A deadline nobody has seen fire is a constant, and a guard nobody has watched fail is
    not a guard. So the record check is run against a clock forced to the day after
    `FIRST_RECORD_DUE` with no record on disk, and must fail; and on the due date itself,
    and must not yet. The date has to match the one DECISIONS E30 pre-registered, so it
    cannot be pushed out in this file alone -- the escape an external audit found in the
    gate check (moving a date to next year turned an overdue gate green).
    """
    print("\n[observed] a record that never arrives is red after %s" % FIRST_RECORD_DUE)
    absent = os.path.join(HERE, "no-such-upstream-contract-record.json")
    if os.path.exists(absent):
        check("the stand-in path for a missing record is really missing", False, absent)
        return
    after, said_after = _record_check_fails(FIRST_RECORD_DUE + datetime.timedelta(days=1),
                                            absent)
    on, said_on = _record_check_fails(FIRST_RECORD_DUE, absent)
    check("no record on the day after its due date is a failure", after, said_after)
    check("  and on the due date itself it is not one yet", not on, said_on)

    with open(DECISIONS, encoding="utf-8") as f:
        row = next((ln for ln in f.read().splitlines() if ln.startswith("| E30 |")), "")
    check("  and the date is the one DECISIONS E30 pre-registered",
          FIRST_RECORD_DUE.isoformat() in row,
          "E30 does not carry %s; a due date moved in one place only is a date moved "
          "silently" % FIRST_RECORD_DUE)


def test_a_record_that_cannot_be_read_is_not_a_missing_one():
    """A file we could not read is not the absence of a file.

    Both used to come back from `_load` as None, so a truncated or conflicted record read
    as "no record yet; production.yml writes it on its next run" -- inside the due window a
    pass, after it a failure blaming a writer that had written. Judged inside the window
    here, so the due date cannot be what makes it red.
    """
    import tempfile
    print("\n[observed] an unreadable record is a failure, not a record still to come")
    for label, body in (("not JSON", '{"date": "2026-09-2'), ("not an object", '["green"]')):
        # Beside this file, not in the system temp dir: that can sit on another drive,
        # where the path the check prints cannot be made relative to the repository.
        fd, path = tempfile.mkstemp(suffix=".json", dir=HERE)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
            failed, said = _record_check_fails(FIRST_RECORD_DUE, path)
        finally:
            os.remove(path)
        check("a record that is %s fails, even inside the due window" % label, failed, said)


def _coverage_source(probes, values, path="field", asked=None):
    """Collect actual list-valued synthetic bodies with stable key/type shape."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "upstream_collection_fixture", os.path.join(HERE, "test_upstream_contract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    bodies = [{path: [1] if i < values else []} for i in range(probes)]
    return {"probes": probes, "asked": probes if asked is None else asked,
            "paths": module.collect(bodies, [path])}


def _freeze_scenario(old, sources, unobserved=(), collapses=(), monitor=False,
                     repeats=1, raw=None, unreadable=False):
    """Exercise a fresh real CLI against private files, with network calls fatal."""
    import copy
    import importlib.util
    import socket
    import tempfile
    import time
    from unittest import mock

    spec = importlib.util.spec_from_file_location(
        "upstream_freeze_scenario", os.path.join(HERE, "test_upstream_contract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    initial = (list(module._COLLAPSES), list(module._UNOBSERVED))
    protected = (module.BASELINE, STATUS)
    original_bytes = [open(path, "rb").read() for path in protected]
    measures, opens, network, other_tests = [], [], [], []
    output = io.StringIO()
    original_open = open
    clock = time.struct_time((2030, 1, 2, 3, 4, 5, 2, 2, 0))
    with tempfile.TemporaryDirectory(prefix="upstream-freeze-") as directory:
        baseline = os.path.join(directory, "baseline.json")
        status = os.path.join(directory, "status.json")
        module.BASELINE = baseline
        if raw is not None or old is not None:
            payload = {"measured_utc": "2026-09-21T02:00:00Z", "engine_paths": 1,
                       "rule": {"value_band": 0.4, "min_for_share": 8}, "sources": old}
            before = raw if raw is not None else (json.dumps(payload) + "\n").encode()
            with original_open(baseline, "wb") as f:
                f.write(before)
        else:
            before = None
        module._COLLAPSES.extend(collapses)

        def measure():
            measures.append(copy.deepcopy(sources))
            module._UNOBSERVED.extend(unobserved)
            return copy.deepcopy(sources), {}

        def track_open(path, mode="r", *args, **kwargs):
            if os.path.abspath(os.fspath(path)) == baseline:
                opens.append(mode)
                if unreadable and mode == "r":
                    raise PermissionError("synthetic existing baseline cannot be read")
            return original_open(path, mode, *args, **kwargs)

        def fatal(*args, **kwargs):
            network.append(repr(args))
            raise AssertionError("offline freeze attempted network or live probe")

        def other_test(name):
            return lambda: other_tests.append(name)

        fields = mock.Mock(incomplete=False, rounds=1)
        fields.table.return_value = {source: set(row["paths"]) for source, row in sources.items()}
        argv = ["test_upstream_contract.py", "--status-json", status] if monitor else [
            "test_upstream_contract.py", "--write"]
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(module, "measure", measure))
            stack.enter_context(mock.patch.object(module, "open", track_open, create=True))
            stack.enter_context(mock.patch.object(module.upstream_fields, "build", return_value=fields))
            stack.enter_context(mock.patch.object(module.time, "gmtime", return_value=clock))
            for name in ("fetch", "get", "fetch_bodies"):
                stack.enter_context(mock.patch.object(module, name, fatal))
            stack.enter_context(mock.patch.object(module.subprocess, "run", fatal))
            stack.enter_context(mock.patch.object(socket, "create_connection", fatal))
            stack.enter_context(mock.patch.object(socket.socket, "connect", fatal))
            stack.enter_context(mock.patch.object(sys, "argv", argv))
            for name in sorted(vars(module)):
                if name.startswith("test_") and name != "test_generated_field_contract":
                    stack.enter_context(mock.patch.object(
                        module, name, other_test(name) if monitor else fatal))
            stack.enter_context(contextlib.redirect_stdout(output))
            results = [module.main() for _ in range(repeats)]
        after = original_open(baseline, "rb").read() if os.path.exists(baseline) else None
        record = json.load(original_open(status, encoding="utf-8")) if monitor else None
        preserved = all(original_open(path, "rb").read() == data
                        for path, data in zip(protected, original_bytes))
        return {"results": results, "before": before, "after": after,
                "opens": opens, "measures": measures, "initial": initial,
                "collapses": list(module._COLLAPSES), "unobserved": list(module._UNOBSERVED),
                "failures": list(module._FAILURES), "passed": module._PASSED,
                "stdout": output.getvalue(), "status": record, "network": network,
                "other_tests": other_tests, "protected": preserved,
                "constants": (module.VALUE_BAND, module.MIN_FOR_SHARE,
                              module.MAX_COLLAPSE_DAYS, module.HISTORY_DAYS)}


def _check_refused_freeze(label, receipt, diagnostic):
    check(label + ": cold CLI refuses", receipt["results"] == [1], receipt["stdout"])
    check(label + ": old bytes are unchanged", receipt["before"] == receipt["after"])
    check(label + ": no baseline write was opened",
          not any(any(c in mode for c in "wax+") for mode in receipt["opens"]),
          repr(receipt["opens"]))
    check(label + ": one measurement pass", len(receipt["measures"]) == 1)
    check(label + ": truthful refusal diagnostic", diagnostic in receipt["stdout"],
          receipt["stdout"])
    check(label + ": no network or public data change",
          not receipt["network"] and receipt["protected"])


def test_cold_freeze_refuses_observed_value_share_collapses():
    """Cold --write must compare first, including a partial nonzero old share."""
    for label, old_hits, now_hits in (("full share to zero", 8, 0),
                                     ("partial old share", 6, 2)):
        old = {"synthetic": _coverage_source(8, old_hits)}
        now = {"synthetic": _coverage_source(8, now_hits)}
        receipt = _freeze_scenario(old, now)
        check(label + ": fresh collapse and blindness lists", receipt["initial"] == ([], []))
        check(label + ": same observed key/type shape",
              old["synthetic"]["paths"]["field"]["key"] == 1.0
              and old["synthetic"]["paths"]["field"]["types"] == ["list"]
              and now["synthetic"]["paths"]["field"]["key"] == 1.0
              and now["synthetic"]["paths"]["field"]["types"] == ["list"])
        _check_refused_freeze(label, receipt, "coverage is collapsed")
        check(label + ": the collapsed source/path is named",
              [name for name, _ in receipt["collapses"]] == ["synthetic:field"]
              and "synthetic:field" in receipt["stdout"], receipt["stdout"])


def test_cold_freeze_keeps_the_strict_R2_boundary_and_probe_floor():
    """The existing share rule stays strict; a small sample gets no new rule."""
    for label, probes, old_hits, now_hits, collapsed in (
            ("equality", 10000, 10000, 6000, False),
            ("just above", 10000, 10000, 6001, False),
            ("just below", 10000, 10000, 5999, True),
            ("under minimum", 7, 7, 0, False),
            ("observed zero stays zero", 8, 0, 0, False)):
        receipt = _freeze_scenario({"synthetic": _coverage_source(probes, old_hits)},
                                   {"synthetic": _coverage_source(probes, now_hits)})
        check(label + ": exact unchanged constants", receipt["constants"] == (0.4, 8, 5, 30))
        check(label + ": strict R2 result", receipt["results"] == [1 if collapsed else 0],
              receipt["stdout"])
        check(label + ": collapse recording", bool(receipt["collapses"]) == collapsed)
        check(label + ": one measurement", len(receipt["measures"]) == 1)
        check(label + ": bytes protected on refusal",
              not collapsed or receipt["before"] == receipt["after"])
        check(label + ": no network or committed data change",
              not receipt["network"] and receipt["protected"])


def test_cold_freeze_success_and_bootstrap_keep_the_usual_payload():
    """A valid re-freeze still writes measured sources, paths, rules and UTC time."""
    sources = {"synthetic": _coverage_source(8, 6),
               "another": _coverage_source(8, 8, path="other")}
    for label, old in (("existing noncollapsed", {"synthetic": _coverage_source(8, 8)}),
                       ("no old file", None),
                       ("intentional shape re-freeze", {"synthetic": _coverage_source(8, 8, "old")})):
        receipt = _freeze_scenario(old, sources)
        check(label + ": writer succeeds", receipt["results"] == [0], receipt["stdout"])
        payload = json.loads(receipt["after"])
        check(label + ": usual payload shape",
              set(payload) == {"measured_utc", "engine_paths", "rule", "sources"})
        check(label + ": current measured UTC timestamp",
              payload["measured_utc"] == "2030-01-02T03:04:05Z")
        check(label + ": current sources and path count",
              payload["sources"] == sources and payload["engine_paths"] == 2)
        check(label + ": unchanged rule constants",
              payload["rule"] == {"value_band": 0.4, "min_for_share": 8})
        check(label + ": usual sorted JSON and final newline",
              receipt["after"] == (json.dumps(payload, indent=1, sort_keys=True) + "\n")
              .replace("\n", os.linesep).encode())
        check(label + ": one measurement and one write",
              len(receipt["measures"]) == 1 and receipt["opens"].count("w") == 1)
        check(label + ": no normal network test was invoked", not receipt["other_tests"])
        check(label + ": no network or public file change",
              not receipt["network"] and receipt["protected"])


def test_cold_freeze_refuses_an_existing_uncomparable_baseline():
    """An unreadable existing file never impersonates no-old-file bootstrap."""
    sources = {"synthetic": _coverage_source(8, 8)}
    for label, raw, unreadable in (("invalid JSON", b'{"sources":', False),
                                    ("list", b'[]', False), ("null", b'null', False),
                                    ("string", b'"baseline"', False),
                                    ("number", b'8', False), ("boolean", b'true', False),
                                    ("read failure", b'{"sources": {}}', True)):
        receipt = _freeze_scenario({}, sources, raw=raw, unreadable=unreadable)
        _check_refused_freeze(label, receipt, "baseline")
        check(label + ": diagnostic explains refusal", "refusing" in receipt["stdout"])


def test_cold_freeze_retains_partial_and_populated_refusal_priority():
    """Already known blindness and collapses are retained, with their old diagnostics."""
    old = {"synthetic": _coverage_source(8, 8)}
    healthy = {"synthetic": _coverage_source(8, 8, asked=9)}
    known = [("already:field", "carried by 100% of probes at baseline, 0% now")]
    partial = [("synthetic", "HTTP 429")]
    for label, unobserved, collapses, diagnostic in (
            ("partial run", partial, [], "partial run"),
            ("known collapse", [], known, "coverage is collapsed"),
            ("known collapse before blindness", partial, known, "coverage is collapsed")):
        receipt = _freeze_scenario(old, healthy, unobserved=unobserved, collapses=collapses)
        _check_refused_freeze(label, receipt, diagnostic)
        check(label + ": existing evidence is not cleared",
              receipt["collapses"] == collapses and receipt["unobserved"] == unobserved)
        if collapses:
            check(label + ": collapsed diagnostic retains priority",
                  "already:field" in receipt["stdout"] and "partial run" not in receipt["stdout"])
        else:
            check(label + ": partial diagnostic names the failed source and cause",
                  "synthetic" in receipt["stdout"] and "HTTP 429" in receipt["stdout"])
    receipt = _freeze_scenario(old, {"synthetic": _coverage_source(8, 0, asked=9)},
                               unobserved=partial)
    _check_refused_freeze("observed trough plus partial run", receipt, "partial run")
    check("the existing partial refusal remains truthful", receipt["unobserved"] == partial)


def test_default_generated_monitor_retains_collapse_names_and_status():
    """Normal comparison and status keep R2 recorded rather than failed, without duplicates."""
    old = {"synthetic": _coverage_source(8, 8)}
    now = {"synthetic": _coverage_source(8, 0)}
    receipt = _freeze_scenario(old, now, monitor=True, repeats=2)
    check("normal monitor records but does not fail a new collapse", receipt["results"] == [0, 0])
    check("repeated normal comparison records the path exactly once",
          [name for name, _ in receipt["collapses"]] == ["synthetic:field"], repr(receipt["collapses"]))
    check("normal comparison keeps the exact collapse detail",
          receipt["collapses"][0][1] == "carried by 100% of probes at baseline, 0% now")
    check("normal key/type/new/removed/fixpoint checks still pass",
          receipt["passed"] == 10 and not receipt["failures"])
    check("normal monitor never rewrites its baseline",
          receipt["before"] == receipt["after"] and receipt["opens"] == ["r", "r"])
    check("normal monitor measures once per comparison", len(receipt["measures"]) == 2)
    status = receipt["status"]
    check("status keeps its ordinary shape", set(status) == {
        "date", "status", "failures", "unobserved_sources", "unobserved_probes",
        "collapsed_paths", "history"})
    check("status records the same path only once",
          status["status"] == "collapsed" and status["collapsed_paths"] == ["synthetic:field"])
    check("status retains one current history row",
          status["history"] == [{"date": "2030-01-02", "status": "collapsed",
                                  "unobserved_sources": [], "collapsed_paths": ["synthetic:field"]}])
    check("status retains failures and observation counts",
          status["failures"] == [] and status["unobserved_sources"] == []
          and status["unobserved_probes"] == 0)
    check("the default monitor still discovers its other tests, including both direct-pool checks",
          len(receipt["other_tests"]) == 14 and receipt["other_tests"].count("test_dexscreener_pool_link") == 2)
    check("monitor is offline and leaves committed data intact",
          not receipt["network"] and receipt["protected"])


def test_default_generated_monitor_keeps_common_observed_and_structural_rules():
    """R2 ignores blind/noncommon paths while normal R1/R3 and engine-shape guards stay active."""
    old = {"synthetic": _coverage_source(8, 8), "blind": _coverage_source(8, 8),
           "old_source": _coverage_source(8, 8)}
    old["synthetic"]["paths"]["removed"] = {"key": 1.0, "value": 1.0, "types": ["list"]}
    now = {"synthetic": _coverage_source(8, 8), "blind": _coverage_source(0, 0, asked=8),
           "new_source": _coverage_source(8, 8)}
    now["synthetic"]["paths"]["field"]["key"] = 0.5
    now["synthetic"]["paths"]["field"]["types"] = ["dict"]
    now["synthetic"]["paths"]["new"] = {"key": 1.0, "value": 0.0, "types": ["list"]}
    receipt = _freeze_scenario(old, now, monitor=True, unobserved=[("blind", "HTTP 503")])
    names = [name for name, _ in receipt["failures"]]
    check("noncommon and unobserved paths do not collapse", receipt["collapses"] == [])
    check("new engine path still fails the normal monitor",
          "synthetic: no unmeasured new path in the engine" in names)
    check("removed engine path still fails the normal monitor",
          "synthetic: no path has silently left the engine" in names)
    check("missing key still fails the normal monitor",
          "synthetic: field still present in every probe" in names)
    check("new type still fails the normal monitor",
          "synthetic: field sends no new JSON type" in names)
    check("blind source asserts nothing about its fields",
          "BLIND blind" in receipt["stdout"] and not any(name.startswith("blind:") for name in names))
    check("normal status priority remains red before blind",
          receipt["results"] == [1] and receipt["status"]["status"] == "red"
          and receipt["status"]["unobserved_sources"] == ["blind"]
          and receipt["status"]["collapsed_paths"] == [])
    check("structural monitor keeps baseline bytes and one measurement",
          receipt["before"] == receipt["after"] and len(receipt["measures"]) == 1)
    check("structural controls make no network or public data change",
          not receipt["network"] and receipt["protected"])


def test_simulator_pool_and_token_claims_reach_the_generated_monitor():
    """A dynamic dictionary key used to hide both sides underneath a visible container."""
    import test_upstream_contract as contract

    source = "honeypot.is"
    claims = {"token.address", "chain.id", "pairAddress", "pair.chainId", "pair.address",
              "pair.pair", "pair.pair.address", "pair.pair.token0", "pair.pair.token1", "withToken.address"}
    fields = contract.upstream_fields.build()
    actual = set(fields.table()[source])
    with open(contract.BASELINE, encoding="utf-8") as f:
        recorded = set(json.load(f)["sources"][source]["paths"])
    check("T161 simulator identity reads are visible at the field analysis fixed point",
          not getattr(fields, "incomplete", False) and claims <= actual, str(sorted(claims - actual)))
    check("T161 each simulator identity read is included in the measured baseline",
          claims <= recorded, str(sorted(claims - recorded)))

    def measurement(pair):
        samples = [{"pair": {"pair": pair}} for _ in range(contract.MIN_FOR_SHARE)]
        paths = actual & {"pair.pair", "pair.pair.token0", "pair.pair.token1"}
        return {source: {"asked": len(samples), "probes": len(samples),
                         "paths": contract.collect(samples, paths)}}

    good = measurement({"token0": "first", "token1": "second"})
    bad = measurement({"renamed": "first", "token1": ["second"]})
    control = _freeze_scenario(good, good, monitor=True)
    broken = _freeze_scenario(good, bad, monitor=True)
    names = [name for name, _ in broken["failures"]]
    check("T161 an unchanged pair passes and a renamed or retyped side is detected",
          control["results"] == [0] and broken["results"] == [1]
          and "honeypot.is: pair.pair.token0 still present in every probe" in names
          and "honeypot.is: pair.pair.token1 sends no new JSON type" in names)
    check("T161 simulator monitor checks are offline and leave the baseline intact",
          all(not run["network"] and run["protected"] and run["before"] == run["after"]
              for run in (control, broken)))


def _refusal_diagnostic_scenario():
    """The real monitor, fixed probes and status writer over deterministic transport."""
    import copy
    import importlib.util
    import socket
    import tempfile
    import types
    from unittest import mock

    spec = importlib.util.spec_from_file_location(
        "upstream_refusal_scenario", os.path.join(HERE, "test_upstream_contract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    healthy = {"field": [1], "honeypotResult": {"isHoneypot": False},
               "simulationResult": {}, "summary": {"risk": "low"},
               "transferFee": {}, "token": {"supply": "100", "decimals": 6}}
    healthy["token_extensions"] = dict.fromkeys(
        set(module.risk._TOKEN2022_SCORED) | set(module.risk._TOKEN2022_NOT_SCORED))
    healthy["token_extensions"].update({
        "mintCloseAuthority": "synthetic authority",
        "transferFeeConfig": {key: {"transferFeeBasisPoints": 1, "maximumFee": "1"}
                              for key in ("olderTransferFee", "newerTransferFee")}})
    private = "synthetic-private-error request-input secret https://private.invalid/"
    rejection = {"error": private * 2048, "field": [1]}
    scripts = {
        module.RUGCHECK_MINTS[0]: [(400, {"error": "Token not found"}, 0)] * 3,
        module.RUGCHECK_MINTS[1]: [(400, rejection, 0)] * 3,
        module.RUGCHECK_MINTS[2]: [(429, rejection, 0), (200, healthy, 0)],
        module.RUGCHECK_MINTS[3]: [(200, "malformed", 0)] * 3,
        module.RUGCHECK_MINTS[4]: [(200, "", 0)] * 3,
        module.RUGCHECK_MINTS[5]: [(200, healthy, 23)] * 3,
        module.RUGCHECK_MINTS[7]: [(200, rejection, 0)] * 3,
    }
    attempts, requests, sleeps, measures, network = {}, [], [], [], []
    stdout = io.StringIO()
    protected = (module.BASELINE, STATUS)
    before = [open(path, "rb").read() for path in protected]
    real_measure = module.measure

    def fake_run(command, **kwargs):
        assert command[:2] == ["curl", "-s"]
        assert kwargs == {"capture_output": True, "encoding": "utf-8", "errors": "replace"}
        url = command[-1]
        requests.append(list(command))
        index = attempts.get(url, 0)
        attempts[url] = index + 1
        row = next((rows[index] if index < len(rows) else (200, healthy, 0)
                    for mint, rows in scripts.items()
                    if url == "https://api.rugcheck.xyz/v1/tokens/%s/report" % mint),
                   (200, healthy, 0))
        if url == module.DEXSCREENER_POOL_ENDPOINT % ("ethereum", module.DEXSCREENER_POOL):
            pair = {"chainId": "ethereum", "pairAddress": module.DEXSCREENER_POOL,
                    "url": "https://dexscreener.com/ethereum/" + module.DEXSCREENER_POOL,
                    "baseToken": {"address": module.WETH},
                    "quoteToken": {"address": "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", "symbol": "USDC"}}
            row = (200, {"pairs": [pair], "pair": pair}, 0)
        if any("chainID=%d" % cid in url for cid in (42161, 137, 10, 43114)):
            row = (400, {"code": 400, "error": "Invalid chain"}, 0)
        code, body, native_exit = row
        text = body if isinstance(body, str) else json.dumps(body)
        return types.SimpleNamespace(stdout=text + "\n" + str(code),
                                     stderr=private, returncode=native_exit)

    def measure():
        result = real_measure()
        measures.append(copy.deepcopy(result))
        return result

    def fatal(*args, **kwargs):
        network.append(True)
        raise AssertionError("refusal acceptance attempted network")

    with tempfile.TemporaryDirectory(prefix="upstream-refusal-") as directory:
        baseline = os.path.join(directory, "baseline.json")
        status = os.path.join(directory, "status.json")
        sources = {name: _coverage_source(8, 8) for name in module.PROBED_TEMPLATES}
        with open(baseline, "w", encoding="utf-8") as f:
            json.dump({"sources": sources}, f)
        legacy = {"date": "2020-01-01", "status": "blind", "failures": [],
                  "unobserved_sources": ["rugcheck"], "unobserved_probes": 4,
                  "collapsed_paths": [], "history": [{"date": "2020-01-01",
                  "status": "blind", "unobserved_sources": ["rugcheck"], "collapsed_paths": []}]}
        with open(status, "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        fields = mock.Mock(incomplete=False, rounds=1)
        fields.table.return_value = {name: {"field"} for name in sources}
        fields.urls.return_value = module.PROBED_TEMPLATES
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(module, "BASELINE", baseline))
            stack.enter_context(mock.patch.object(module.subprocess, "run", fake_run))
            stack.enter_context(mock.patch.object(module.time, "sleep", sleeps.append))
            stack.enter_context(mock.patch.object(module, "measure", measure))
            stack.enter_context(mock.patch.object(module.upstream_fields, "build", return_value=fields))
            stack.enter_context(mock.patch.object(module, "test_owner_power_rpc_contract", lambda: None))
            stack.enter_context(mock.patch.object(module, "_owner_rpc_open", fatal))
            stack.enter_context(mock.patch.object(socket.socket, "connect", fatal))
            stack.enter_context(mock.patch.object(socket, "create_connection", fatal))
            stack.enter_context(mock.patch.object(sys, "argv", ["contract", "--status-json", status]))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            result = module.main()
            with open(status, encoding="utf-8") as f:
                payload = json.load(f)
            # A repeat of an already fixed purpose must fail visibly before another request.
            bounded = False
            count_before = len(requests)
            if payload.get("probe_diagnostics"):
                try:
                    module.fetch("rugcheck", "https://private.invalid/" + private, probe="fields-01")
                except (ValueError, RuntimeError):
                    bounded = len(requests) == count_before
        with mock.patch.dict(globals(), STATUS=status):
            readable = _load() == payload
        return {"module": module, "result": result, "status": payload, "legacy": legacy,
                "requests": requests, "sleeps": sleeps, "measures": measures,
                "stdout": stdout.getvalue(), "private": private, "bounded": bounded,
                "readable": readable, "network": network,
                "protected": all(open(path, "rb").read() == raw for path, raw in zip(protected, before))}


def _nested_refusal_scenario(gecko_bodies):
    """A real field monitor and status handoff for every fixed Gecko probe."""
    import copy
    import importlib.util
    import socket
    import tempfile
    import types
    from unittest import mock

    spec = importlib.util.spec_from_file_location(
        "upstream_nested_refusal_scenario", os.path.join(HERE, "test_upstream_contract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output, requests, sleeps, measures, network = io.StringIO(), [], [], [], []
    protected = (module.BASELINE, STATUS)
    before = [open(path, "rb").read() for path in protected]
    original_measure = module.measure

    def fake_run(command, **kwargs):
        assert command[:2] == ["curl", "-s"] and command[-3:-1] == ["-w", "\n%{http_code}"]
        assert kwargs == {"capture_output": True, "encoding": "utf-8", "errors": "replace"}
        requests.append(list(command))
        prefix = "https://api.geckoterminal.com/api/v2/"
        body = gecko_bodies[module.GECKO_PATHS.index(command[-1][len(prefix):])] if (
            command[-1].startswith(prefix)) else {"field": [1]}
        return types.SimpleNamespace(stdout=json.dumps(body) + "\n200", stderr="", returncode=0)

    def measure():
        result = original_measure()
        measures.append(copy.deepcopy(result))
        return result

    def fatal(*args, **kwargs):
        network.append(True)
        raise AssertionError("nested refusal acceptance attempted network")

    with tempfile.TemporaryDirectory(prefix="upstream-nested-refusal-") as directory:
        baseline, status = [os.path.join(directory, name + ".json") for name in ("baseline", "status")]
        sources = {name: _coverage_source(8, 8) for name in module.PROBED_TEMPLATES}
        with open(baseline, "w", encoding="utf-8") as f:
            json.dump({"sources": sources}, f)
        baseline_before = open(baseline, "rb").read()
        fields = mock.Mock(incomplete=False, rounds=1)
        fields.table.return_value = {name: {"field"} for name in sources}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(module, "BASELINE", baseline))
            stack.enter_context(mock.patch.object(module.subprocess, "run", fake_run))
            stack.enter_context(mock.patch.object(module.time, "sleep", sleeps.append))
            stack.enter_context(mock.patch.object(module, "measure", measure))
            stack.enter_context(mock.patch.object(module.upstream_fields, "build", return_value=fields))
            stack.enter_context(mock.patch.object(module, "_owner_rpc_open", fatal))
            stack.enter_context(mock.patch.object(socket.socket, "connect", fatal))
            stack.enter_context(mock.patch.object(socket, "create_connection", fatal))
            stack.enter_context(mock.patch.object(sys, "argv", ["contract", "--status-json", status]))
            for name in vars(module):
                if name.startswith("test_") and name != "test_generated_field_contract":
                    stack.enter_context(mock.patch.object(module, name, lambda: None))
            stack.enter_context(contextlib.redirect_stdout(output))
            result = module.main()
        with open(status, encoding="utf-8") as f:
            payload = json.load(f)
        return {"module": module, "result": result, "status": payload, "stdout": output.getvalue(),
                "requests": requests, "sleeps": sleeps, "measures": measures, "network": network,
                "baseline_exact": open(baseline, "rb").read() == baseline_before,
                "protected": all(open(path, "rb").read() == raw for path, raw in zip(protected, before))}


def test_upstream_refusal_diagnostics_survive_the_real_monitor_and_status_handoff():
    """Fixed safe probe purposes retain bounded attempts without voting failed bodies in."""
    receipt = _refusal_diagnostic_scenario()
    module, status = receipt["module"], receipt["status"]
    diagnostic = status.get("probe_diagnostics") or {}
    probes = diagnostic.get("probes") or []
    by_probe = {(row["source"], row["probe"]): row for row in probes}
    expected = {(source, "fields-%02d" % (index + 1))
                for source, count in (("rugcheck", 16), ("honeypot.is", 8),
                                      ("dexscreener", 8), ("geckoterminal", 8))
                for index in range(count)}
    expected |= {("honeypot.is", "facts"), ("rugcheck", "extensions"), ("dexscreener", "pool-link")}
    expected |= {("honeypot.is", "chains-%02d" % index) for index in range(1, 8)}
    check("every fixed probe has a distinct safe position or purpose", set(by_probe) == expected
          and len(probes) == 50, repr(sorted(by_probe)))
    check("diagnostics use an explicit version", diagnostic.get("version") == 1)
    reason_cases = {1: ["token_not_found"] * 3, 2: ["vendor_rejected"] * 3,
                    3: ["rate_limited", "ok"], 4: ["malformed_body"] * 3,
                    5: ["empty_body"] * 3, 6: ["transport_failed"] * 3,
                    7: ["ok"], 8: ["vendor_rejected"] * 3}
    for index, expected_reasons in reason_cases.items():
        row = by_probe.get(("rugcheck", "fields-%02d" % index), {})
        attempts = row.get("attempts") or []
        check("fixed RugCheck probe %d keeps every attempt reason" % index,
              [attempt.get("reason") for attempt in attempts] == expected_reasons, repr(attempts))
        check("fixed RugCheck probe %d keeps HTTP, native exit and usable flag" % index,
              bool(attempts) and all(set(attempt) == {
                  "http_status", "transport_exit", "usable_body", "reason"} for attempt in attempts)
              and [attempt["http_status"] for attempt in attempts] == (
                  ["400"] * 3 if index in (1, 2) else ["429", "200"] if index == 3
                  else ["200"] * len(expected_reasons))
              and all(attempt["transport_exit"] == (23 if index == 6 else 0)
                      and attempt["usable_body"] is (attempt["reason"] == "ok") for attempt in attempts))
    native = by_probe.get(("rugcheck", "fields-06"), {}).get("attempts") or []
    check("parseable partial HTTP200 never overrides native transport failure",
          len(native) == 3 and all(row["http_status"] == "200" and row["transport_exit"] == 23
                                  and not row["usable_body"] for row in native))
    check("failed risk fields are unobserved throughout measure",
          len(receipt["measures"]) == 1 and receipt["measures"][0][0]["rugcheck"]["probes"] == 10
          and len(receipt["measures"][0][1]["rugcheck"]) == 10)
    negatives = [by_probe.get(("honeypot.is", "chains-%02d" % index), {}) for index in range(4, 8)]
    check("expected negative chain purposes stay distinct from blindness",
          all(row.get("counts_for_blindness") is False and len(row.get("attempts", [])) == 3
              and all(attempt["reason"] == "invalid_chain" for attempt in row["attempts"])
              for row in negatives)
          and status["unobserved_probes"] == 6 and status["unobserved_sources"] == ["rugcheck"])
    check("legacy status priority and history semantics survive additive diagnostics",
          receipt["result"] == 0 and not module._FAILURES and status["status"] == "blind"
          and status["history"][0] == receipt["legacy"]["history"][0]
          and all("probe_diagnostics" not in row for row in status["history"]))
    check("existing status reader accepts additive diagnostics", receipt["readable"])
    check("source aggregates preserve every recorded and usable probe",
          diagnostic.get("source_counts") == {
              "rugcheck": {"probes": 17, "usable": 11, "blind": 6, "blindness_excluded": 0},
              "honeypot.is": {"probes": 16, "usable": 12, "blind": 0, "blindness_excluded": 7},
              "dexscreener": {"probes": 9, "usable": 9, "blind": 0, "blindness_excluded": 0},
              "geckoterminal": {"probes": 8, "usable": 8, "blind": 0, "blindness_excluded": 0}})
    public = json.dumps(diagnostic) + receipt["stdout"]
    forbidden = [receipt["private"], "https://", "synthetic authority", "request-input", "secret"]
    forbidden += module.RUGCHECK_MINTS + [address for address, _ in module.HONEYPOT_TOKENS]
    check("public diagnostics contain no inputs, URL, body or error prose",
          bool(probes) and not any(value in public for value in forbidden))
    check("diagnostic schema has no arbitrary text or input hashes",
          bool(probes) and all(set(row) == {"source", "probe", "counts_for_blindness", "attempts"}
                               for row in probes))
    check("console preserves concise retry and transport outcomes",
          "rugcheck/fields-03" in receipt["stdout"] and "rate_limited" in receipt["stdout"]
          and "transport_failed" in receipt["stdout"] and "exit=23" in receipt["stdout"])
    check("production reports a fixed probe ID before each attempt, including retries",
          "Probing rugcheck/fields-03 attempt 2" in receipt["stdout"]
          and receipt["stdout"].count("Probing ") == len(receipt["requests"]))
    check("historical source-only records are explicitly insufficient for reconstruction",
          "historical" in receipt["stdout"].lower()
          and "cannot reconstruct" in receipt["stdout"].lower()
          and "probe_diagnostics" not in receipt["legacy"])
    check("bounded probes, attempts and serialized diagnostics fail visibly on overflow",
          receipt["bounded"] and len(probes) == 50
          and all(1 <= len(row["attempts"]) <= 3 for row in probes)
          and len((json.dumps(diagnostic, indent=1, sort_keys=True) + "\n").encode()) <= 65536)
    check("fixed request set including one direct pool read, with bounded retries and pacing",
          len(receipt["requests"]) == 71
          and receipt["sleeps"].count(20.0) == 1 and receipt["sleeps"].count(3.0) == 20
          and receipt["sleeps"].count(5.0) == 8 and receipt["sleeps"].count(1.5) == 32
          and receipt["sleeps"].count(2.0) == 7
          and all(command[2:6] == ["-m", "30", "-A", "vetagent-contract-test"]
                  for command in receipt["requests"]))
    check("acceptance uses only fake transport and protects committed artifacts",
          not receipt["network"] and receipt["protected"])

    private = "NESTED_PRIVATE_ERROR https://private.invalid/request-input secret"
    error_body = lambda code: {"status": {"error_code": code, "error_message": private * 2048}}
    cases = (
        ("documented nested rate limit", [error_body(429) for _ in range(8)], True),
        ("all set nested code values", [error_body(code) for code in (0, "429", "0", "", False, {}, [], 1)], True),
        ("absent and null nested code", [
            {"field": [1]}, {"field": [1], "status": None}, {"field": [1], "status": {}},
            {"field": [1], "status": {"error_code": None, "error_message": private}},
            {"field": [1], "status": "ok"}, {"field": [1], "status": False},
            {"field": [1], "status": []}, {"field": [1], "status": {"message": "ok"}}], False),
    )
    for label, bodies, rejected in cases:
        nested = _nested_refusal_scenario(bodies)
        module, status = nested["module"], nested["status"]
        diagnostic = status["probe_diagnostics"]
        gecko = [row for row in diagnostic["probes"] if row["source"] == "geckoterminal"]
        check(label + ": engine predicate matches explicit rejection expectation",
              all(module.risk._is_error_body(body) is rejected for body in bodies))
        check(label + ": failed documents never become field observations",
              len(nested["measures"]) == 1
              and nested["measures"][0][0]["geckoterminal"]["probes"] == (0 if rejected else 8)
              and len(nested["measures"][0][1]["geckoterminal"]) == (0 if rejected else 8)
              and nested["result"] == 0 and not module._FAILURES)
        check(label + ": all fixed probes keep every safe HTTP200 attempt",
              len(gecko) == 8 and all(row["probe"] == "fields-%02d" % (index + 1)
                  and row["counts_for_blindness"] is True
                  and row["attempts"] == [{"http_status": "200", "transport_exit": 0,
                      "usable_body": not rejected, "reason": "vendor_rejected" if rejected else "ok"}]
                      * (3 if rejected else 1) for index, row in enumerate(gecko)))
        check(label + ": source aggregates and status preserve blindness",
              diagnostic["source_counts"]["geckoterminal"] == {
                  "probes": 8, "usable": 0 if rejected else 8, "blind": 8 if rejected else 0,
                  "blindness_excluded": 0}
              and status["unobserved_sources"] == (["geckoterminal"] if rejected else [])
              and status["unobserved_probes"] == (8 if rejected else 0)
              and status["status"] == ("blind" if rejected else "green"))
        public = json.dumps(status) + nested["stdout"] + repr(module._UNOBSERVED)
        check(label + ": nested Vendor prose stays private",
              not any(value in public for value in (private, "NESTED_PRIVATE_ERROR", "https://", "secret")))
        check(label + ": original requests and HTTP-based pacing remain unchanged",
              len(nested["requests"]) == (56 if rejected else 40)
              and nested["sleeps"].count(3.0) == (16 if rejected else 0)
              and nested["sleeps"].count(20.0) == 0 and nested["sleeps"].count(5.0) == 8
              and nested["sleeps"].count(1.5) == 32)
        check(label + ": fake transport protects baseline and committed artifacts",
              not nested["network"] and nested["baseline_exact"] and nested["protected"])


def test_daily_monitor_keeps_independent_observations_on_timeout():
    """Exercise the production shell without network, credentials or a writable checkout."""
    import subprocess
    import tempfile
    import textwrap
    from pathlib import Path
    from test_bot_commits_stay_green import _find_bash

    workflow = (Path(ROOT) / ".github/workflows/production.yml").read_text(encoding="utf-8")
    observed = workflow.split("      - name: Record what the upstream", 1)[1]
    probe, rest = observed.split("      - name: Commit\n", 1)
    commit, pages = rest.split("      - name: Regenerate the pages that quote it\n", 1)
    check("the bounded monitor cannot skip independent observations or their pages",
          "timeout --kill-after=15s 10m " in probe and "id: contract" in probe
          and "if: ${{ !cancelled() && steps.contract.outcome != 'skipped' }}" in commit
          and "id: observations" in commit
          and "if: ${{ !cancelled() && steps.observations.outcome == 'success' }}" in pages)
    bash, _, why = _find_bash()
    if not bash:
        print("  NOTE  daily monitor shell not exercised: %s" % why)
        return
    command = textwrap.dedent(probe.split("        run: |\n", 1)[1].split("\n      #", 1)[0])
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        status = root / "bench/production/upstream_contract.json"
        status.parent.mkdir(parents=True)
        old = b'{"date":"2020-01-01","status":"green","history":[{"date":"2020-01-01"}]}'
        stub = root / "tests/test_upstream_contract.py"
        stub.parent.mkdir()
        stub.write_text(
            "import os, sys\n"
            "sys.path.insert(0, %r)\n" % HERE +
            "import test_upstream_contract as monitor\n"
            "case = os.environ['SCENARIO']\n"
            "if case == 'crash': sys.exit(1)\n"
            "for key in list(vars(monitor)):\n"
            "    if key.startswith('test_'): delattr(monitor, key)\n"
            "if case == 'blind': monitor._UNOBSERVED.append(('rugcheck', 'fixture'))\n"
            "if case == 'red': monitor._FAILURES.append(('fixture', 'shape changed'))\n"
            "result = monitor.main()\n"
            "sys.exit(124 if case == 'timeout' else result)\n", encoding="utf-8")
        for case in ("timeout", "crash", "blind", "red", "green"):
            status.write_bytes(old)
            run = subprocess.run([bash, "-e", "-c", command], cwd=temp, capture_output=True,
                                 text=True, timeout=20, env=dict(os.environ, SCENARIO=case,
                                 RUNNER_TEMP=temp, PYTHONDONTWRITEBYTECODE="1"))
            if case in ("timeout", "crash"):
                check(case + " fails visibly without advancing the previous green",
                      run.returncode != 0 and "unavailable" in run.stdout
                      and status.read_bytes() == old, run.stderr)
            else:
                payload = json.loads(status.read_bytes())
                check(case + " records the completed result and retains history",
                      run.returncode == 0 and payload["status"] == case
                      and len(payload["history"]) == 2, run.stderr)


def test_freeze_acceptance_uses_the_existing_offline_registration():
    """The additive cases run through the unchanged discovered runner and CI step."""
    with open(os.path.join(ROOT, ".github", "workflows", "test.yml"), encoding="utf-8") as f:
        workflow = f.read()
    check("the observed guard remains registered exactly once",
          workflow.count("run: python tests/test_upstream_contract_is_observed.py") == 1)
    check("the discovered runner sees every new freeze case",
          sum(name.startswith("test_") for name in globals()) == 19
          and callable(globals().get("test_simulator_pool_and_token_claims_reach_the_generated_monitor"))
          and callable(globals().get("test_daily_monitor_keeps_independent_observations_on_timeout"))
          and callable(globals().get(
              "test_upstream_refusal_diagnostics_survive_the_real_monitor_and_status_handoff"))
          and all(callable(globals().get(name)) for name in (
              "test_chain_probe_observations_do_not_turn_missing_answers_into_unsupported",
              "test_chain_probe_observed_negatives_and_schema_changes_remain_hard_failures",
              "test_chain_probe_attempt_recovery_keeps_the_fixed_schedule",
              "test_chain_probe_diagnostics_preserve_truth_through_status")))


# T-076 fixed synthetic chain observations; expectations are frozen before execution.
# Row: id, seven scripted sequences, believed-ID overrides, observation codes,
# failure labels, native exit, status, source counts, consumed attempts, requests,
# sleep counts (2s,3s,20s). S/N/U/A mean supported/negative/unknown/schema absence.
_CHAIN_OBSERVATION_CASES = (
    ('A00-healthy', ('S', 'S', 'S', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('A01-base-transport', ('S', 'S', 'UUU', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A02-base-and-arbitrum-unobserved', ('S', 'S', 'UUU', 'UUU', 'NNN', 'NNN', 'NNN'), {}, 'SSUUNNN', (), 0, 'blind', (7, 2, 2, 5), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A03-all-unobserved', ('UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU'), {}, 'UUUUUUU', (), 0, 'blind', (7, 0, 7, 0), (3, 3, 3, 3, 3, 3, 3), 21, (7, 14, 0)),
    ('A04-unsupported-position-unobserved', ('S', 'S', 'S', 'UUU', 'NNN', 'NNN', 'NNN'), {}, 'SSSUNNN', (), 0, 'blind', (7, 3, 1, 6), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('A05-base-R', ('S', 'S', 'RRR', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 8, 2)),
    ('A06-base-V', ('S', 'S', 'VVV', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A07-base-M', ('S', 'S', 'MMM', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A08-base-E', ('S', 'S', 'EEE', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A09-base-P', ('S', 'S', 'PPP', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A10-base-I', ('S', 'S', 'III', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('A11-base-O', ('S', 'S', 'OOO', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('B00-required-confirmed-negative', ('S', 'S', 'NNN', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSNNNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('B01-all-confirmed-negative', ('NNN', 'NNN', 'NNN', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'NNNNNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 0, 0, 7), (3, 3, 3, 3, 3, 3, 3), 21, (7, 14, 0)),
    ('B02-new-supported-chain', ('S', 'S', 'S', 'S', 'NNN', 'NNN', 'NNN'), {}, 'SSSSNNN', ('nothing new is being refused for no reason',), 1, 'red', (7, 4, 0, 7), (1, 1, 1, 1, 3, 3, 3), 13, (7, 6, 0)),
    ('B03-required-observed-schema-absence', ('S', 'S', 'A', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSANNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped', 'base chain response has honeypotResult'), 1, 'red', (7, 3, 0, 7), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('B04-nonrequired-observed-schema-absence', ('S', 'S', 'S', 'A', 'NNN', 'NNN', 'NNN'), {}, 'SSSANNN', ('arbitrum chain response has honeypotResult',), 1, 'red', (7, 4, 0, 7), (1, 1, 1, 1, 3, 3, 3), 13, (7, 6, 0)),
    ('B05-wrong-static-id-healthy', ('S', 'S', 'S', 'NNN', 'NNN', 'NNN', 'NNN'), {'base': 0}, 'SSSNNNN', ('base maps to chain id 8453',), 1, 'red', (7, 3, 0, 7), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('B06-wrong-static-id-all-unobserved', ('UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU'), {'base': 0}, 'UUUUUUU', ('base maps to chain id 8453',), 1, 'red', (7, 0, 7, 0), (3, 3, 3, 3, 3, 3, 3), 21, (7, 14, 0)),
    ('B07-confirmed-negative-with-neighbor-outage', ('S', 'S', 'NNN', 'UUU', 'NNN', 'NNN', 'NNN'), {}, 'SSNUNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('B08-believed-chain-outside-fixed-probe-roster', ('S', 'S', 'S', 'NNN', 'NNN', 'NNN', 'NNN'), {'unprobed_test_chain': 777}, 'SSSNNNN', ('nothing we rely on has been dropped',), 1, 'red', (7, 3, 0, 7), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('C00-negative-transport-transport', ('S', 'S', 'NUU', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSNNNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('C01-transport-negative-transport', ('S', 'S', 'UNU', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSNNNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('C02-transport-transport-negative', ('S', 'S', 'UUN', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSNNNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('C03-recovered-positive', ('S', 'S', 'UUS', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('C04-negative-recovered-positive', ('S', 'S', 'NUS', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('C05-existing-positive-early-return', ('S', 'S', 'NSU', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 2, 3, 3, 3, 3), 16, (7, 9, 0)),
    ('C06-rate-limit-recovered-positive', ('S', 'S', 'RS', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 2, 3, 3, 3, 3), 16, (7, 8, 1)),
    ('D00-v1-healthy-handoff', ('S', 'S', 'S', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSSNNNN', (), 0, 'green', (7, 3, 0, 7), (1, 1, 1, 3, 3, 3, 3), 15, (7, 8, 0)),
    ('D01-v1-unknown-handoff', ('S', 'S', 'UUU', 'NNN', 'NNN', 'NNN', 'NNN'), {}, 'SSUNNNN', (), 0, 'blind', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
    ('D02-v1-all-unknown-persistence', ('UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU', 'UUU'), {}, 'UUUUUUU', (), 0, 'blind', (7, 0, 7, 0), (3, 3, 3, 3, 3, 3, 3), 21, (7, 14, 0)),
    ('D03-v1-red-before-blind', ('S', 'S', 'NNN', 'UUU', 'NNN', 'NNN', 'NNN'), {}, 'SSNUNNN', ('at least the three we rely on answer', 'nothing we rely on has been dropped'), 1, 'red', (7, 2, 1, 6), (1, 1, 3, 3, 3, 3, 3), 17, (7, 10, 0)),
)
_CHAIN_OBSERVATION_ORDER = (
    ("ethereum", 1, "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"),
    ("bsc", 56, "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c"),
    ("base", 8453, "0x4200000000000000000000000000000000000006"),
    ("arbitrum", 42161, "0x82aF49447D8a07e3bd95BD0d56f35241523fBab1"),
    ("polygon", 137, "0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270"),
    ("optimism", 10, "0x4200000000000000000000000000000000000006"),
    ("avalanche", 43114, "0xB31f66AA3C1e785363F0875A1B74E27b85FD66c7"),
)


def _chain_observation_scenario(case):
    """One actual main/fetch/chain/status invocation, fixed inputs, fatal real effects.

    All observations below come from the actual returned body or diagnostic row.
    Independent literal expectations are the Root-adopted case table, not main output.
    """
    import copy
    import importlib.util
    import socket
    import subprocess
    import tempfile
    import types
    import urllib.request
    from unittest import mock

    (name, scripts, overrides, observation_codes, expected_failures, expected_exit,
     expected_status, expected_counts, consumed, request_count, sleep_counts) = case
    assert len(scripts) == len(consumed) == len(observation_codes) == 7
    assert all(1 <= len(seq) <= 3 and 1 <= n <= len(seq) for seq, n in zip(scripts, consumed))
    refs = tuple("chains-%02d" % i for i in range(1, 8))
    urls = {"https://api.honeypot.is/v2/IsHoneypot?address=%s&chainID=%d" % (address, cid): ref
            for ref, (_chain, cid, address) in zip(refs, _CHAIN_OBSERVATION_ORDER)}
    reasons = {"S": "ok", "A": "ok", "N": "invalid_chain", "U": "transport_failed",
               "R": "rate_limited", "V": "vendor_rejected", "M": "malformed_body",
               "E": "empty_body", "P": "transport_failed", "I": "transport_failed", "O": "transport_failed"}
    codes = {"S": "200", "A": "200", "N": "400", "U": "000", "R": "429", "V": "400",
             "M": "200", "E": "200", "P": "200", "I": "400", "O": "no response"}
    native = {"S": 0, "A": 0, "N": 0, "U": 28, "R": 0, "V": 0,
              "M": 0, "E": 0, "P": 23, "I": 28, "O": None}
    private = "CHAIN_PRIVATE_ERROR request-input secret https://private.invalid/"
    positive = {"honeypotResult": {"isHoneypot": False}}
    negative = {"code": 400, "error": "Invalid chain"}
    bodies = {"S": positive, "A": {"schema_fixture": True}, "N": negative, "I": negative,
              "U": "", "R": {"error": private}, "V": {"error": private},
              "M": "{malformed", "E": "", "P": positive}
    requests, sleeps, events, effects, unobserved_events = [], [], [], [], []
    attempts, observations, active = {}, {}, {"probe": None}
    stdout, reader_output = io.StringIO(), io.StringIO()
    source_path = os.path.join(HERE, "test_upstream_contract.py")
    protected = (source_path, os.path.join(HERE, "upstream_baseline.json"), STATUS,
                 os.path.join(ROOT, "src", "risk.py"), os.path.join(ROOT, "tools", "upstream_fields.py"),
                 os.path.join(ROOT, ".github", "workflows", "test.yml"))
    before = {}
    for path in protected:
        with open(path, "rb") as handle:
            before[path] = handle.read()
    saved_path = list(sys.path)
    result, escaped, module, payload, readable = None, None, None, {}, False
    persistence = {}
    legacy = {"date": "2020-01-01", "status": "blind", "failures": [],
              "unobserved_sources": ["rugcheck"], "unobserved_probes": 4,
              "collapsed_paths": [], "history": [{"date": "2020-01-01", "status": "blind",
              "unobserved_sources": ["rugcheck"], "collapsed_paths": []}]}

    def fatal(*args, **kwargs):
        effects.append("unexpected_network_or_process")
        raise AssertionError("chain acceptance refused an unexpected effect")

    def fake_run(command, **kwargs):
        prefix = ["curl", "-s", "-m", "30", "-A", "vetagent-contract-test", "-w", "\n%{http_code}"]
        if (not isinstance(command, list) or command[:-1] != prefix or command[-1] not in urls
                or kwargs != {"capture_output": True, "encoding": "utf-8", "errors": "replace"}):
            return fatal()
        ref = urls[command[-1]]
        index = attempts.get(ref, 0)
        seq = scripts[refs.index(ref)]
        if ref != active["probe"] or index >= len(seq) or index >= 3:
            return fatal()
        attempts[ref] = index + 1
        requests.append((ref, index + 1))
        events.append(("request", ref, index + 1))
        kind = seq[index]
        if kind == "O":
            raise OSError("synthetic transport refusal")
        body = bodies[kind]
        text = body if isinstance(body, str) else json.dumps(body)
        return types.SimpleNamespace(stdout=text + "\n" + codes[kind],
                                     stderr=private, returncode=native[kind])

    def fake_sleep(seconds):
        sleeps.append(seconds)
        events.append(("sleep", seconds))

    class UnobservedTrace(list):
        def append(self, row):
            unobserved_events.append(active["probe"])
            super().append(row)

    try:
        with tempfile.TemporaryDirectory(prefix="chain-observation-") as directory:
            status_path = os.path.join(directory, "status.json")
            with open(status_path, "w", encoding="utf-8") as handle:
                json.dump(legacy, handle)
            with contextlib.ExitStack() as stack:
                for obj, attr, replacement in ((subprocess, "run", fatal), (subprocess, "Popen", fatal),
                        (socket.socket, "connect", fatal), (socket.socket, "connect_ex", fatal),
                        (socket, "create_connection", fatal), (urllib.request, "urlopen", fatal),
                        (urllib.request.OpenerDirector, "open", fatal)):
                    stack.enter_context(mock.patch.object(obj, attr, replacement))
                stack.enter_context(contextlib.redirect_stdout(stdout))
                spec = importlib.util.spec_from_file_location("chain_observation_" + name.replace("-", "_"), source_path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                original_fetch = module.fetch

                def observed_fetch(source, url, record=True, *, probe):
                    active["probe"] = probe
                    body = original_fetch(source, url, record=record, probe=probe)
                    row = next((r for r in module._PROBE_DIAGNOSTICS if r["source"] == source and r["probe"] == probe), {})
                    observations[probe] = ("supported" if body is not None and "honeypotResult" in body else
                        "observed_schema_absence" if body is not None else "confirmed_unsupported"
                        if any(a["reason"] == "invalid_chain" for a in row.get("attempts", ())) else "unknown")
                    return body

                believed = dict(module.risk._SIMULATOR_CHAIN_IDS)
                believed.update(overrides)
                stack.enter_context(mock.patch.object(module.risk, "_SIMULATOR_CHAIN_IDS", believed))
                stack.enter_context(mock.patch.object(module, "fetch", observed_fetch))
                stack.enter_context(mock.patch.object(module, "_UNOBSERVED", UnobservedTrace()))
                stack.enter_context(mock.patch.object(module.subprocess, "run", fake_run))
                stack.enter_context(mock.patch.object(module.time, "sleep", fake_sleep))
                stack.enter_context(mock.patch.object(module, "_owner_rpc_open", fatal))
                stack.enter_context(mock.patch.object(sys, "argv", ["contract", "--status-json", status_path]))
                for function in list(vars(module)):
                    if function.startswith("test_") and function != "test_simulator_chain_coverage":
                        stack.enter_context(mock.patch.object(module, function, lambda: None))
                try:
                    result = module.main()
                except Exception as exc:
                    escaped = type(exc).__name__
                if os.path.exists(status_path):
                    with open(status_path, encoding="utf-8") as handle:
                        payload = json.load(handle)
                with mock.patch.dict(globals(), STATUS=status_path):
                    readable = _load() == payload
                if name == "D02-v1-all-unknown-persistence":
                    today = datetime.date.fromisoformat(payload["date"])
                    for days in (5, 6):
                        replay = copy.deepcopy(payload)
                        current = payload["history"][-1]
                        replay["history"] = copy.deepcopy(legacy["history"]) + [
                            dict(current, date=(today - datetime.timedelta(days=i)).isoformat())
                            for i in reversed(range(days))]
                        with open(status_path, "w", encoding="utf-8") as handle:
                            json.dump(replay, handle)
                        with mock.patch.dict(globals(), STATUS=status_path, _FAILURES=[], _PASSED=0):
                            with contextlib.redirect_stdout(reader_output):
                                test_no_upstream_has_been_unobserved_for_a_week()
                            persistence[days] = [label for label, _ in _FAILURES]
                        with mock.patch.dict(globals(), STATUS=status_path):
                            readable = readable and _load() == replay
    except Exception as exc:
        escaped = type(exc).__name__
    finally:
        sys.path[:] = saved_path
    protected_exact = True
    for path, original in before.items():
        with open(path, "rb") as handle:
            protected_exact = protected_exact and handle.read() == original
    diagnostic = payload.get("probe_diagnostics") or {}
    rows = diagnostic.get("probes") or []
    failures = [label for label, _ in getattr(module, "_FAILURES", ())]
    expected_observations = dict(zip(refs, ({"S": "supported", "N": "confirmed_unsupported",
        "U": "unknown", "A": "observed_schema_absence"}[code] for code in observation_codes)))
    expected_unknown = [ref for ref, kind in expected_observations.items() if kind == "unknown"]
    expected_events, expected_attempts = [], []
    for ref, seq, count in zip(refs, scripts, consumed):
        actual_seq = seq[:count]
        expected_attempts.append([{"http_status": codes[kind], "transport_exit": native[kind],
                                  "usable_body": kind in ("S", "A"), "reason": reasons[kind]} for kind in actual_seq])
        for index in range(count):
            if index:
                expected_events.append(("sleep", 20.0 if codes[seq[index-1]] == "429" else 3.0))
            expected_events.append(("request", ref, index + 1))
        expected_events.append(("sleep", 2.0))
    public = json.dumps(diagnostic) + stdout.getvalue()
    check("T076 %s actual main completes without harness exception" % name, escaped is None, str(escaped))
    check("T076 %s uses only fixed stub transport and preserves original bytes" % name,
          not effects and protected_exact)
    check("T076 %s keeps the exact fixed request and sleep trace" % name,
          events == expected_events and len(requests) == request_count
          and tuple(sleeps.count(value) for value in (2.0, 3.0, 20.0)) == sleep_counts)
    check("T076 %s diagnostic rows retain version1 and seven fixed purposes" % name,
          set(diagnostic) == {"version", "probes", "source_counts"}
          and diagnostic.get("version") == 1 and len(rows) == 7
          and [(r.get("source"), r.get("probe")) for r in rows] == [("honeypot.is", ref) for ref in refs]
          and all(set(row) == {"source", "probe", "counts_for_blindness", "attempts"} for row in rows))
    check("T076 %s preserves all attempt enums and native/HTTP evidence" % name,
          [row.get("attempts") for row in rows] == expected_attempts)
    check("T076 %s distinguishes observed positive negative unknown and schema absence" % name,
          observations == expected_observations)
    check("T076 %s unknown probes are counted once and never falsely excluded" % name,
          unobserved_events == expected_unknown
          and [row.get("counts_for_blindness") for row in rows] == [ref in expected_unknown for ref in refs]
          and payload.get("unobserved_probes") == len(expected_unknown)
          and payload.get("unobserved_sources") == (["honeypot.is"] if expected_unknown else []))
    check("T076 %s retains the frozen source counts and native/status priority" % name,
          diagnostic.get("source_counts") == {"honeypot.is": dict(zip(
              ("probes", "usable", "blind", "blindness_excluded"), expected_counts))}
          and result == expected_exit and payload.get("status") == expected_status)
    check("T076 %s preserves every deciding hard failure family" % name,
          sorted(failures) == sorted(expected_failures), repr(failures))
    check("T076 %s roundtrips through the real status reader and legacy history" % name,
          readable and payload.get("history", [])[:1] == legacy["history"]
          and all("probe_diagnostics" not in row for row in payload.get("history", [])))
    check("T076 %s diagnostics stay bounded and contain no request/body/error text" % name,
          not any(value in public for value in (private, "CHAIN_PRIVATE_ERROR", "request-input", "secret", "https://"))
          and not any(address in public for _chain, _cid, address in _CHAIN_OBSERVATION_ORDER)
          and getattr(module, "_MAX_DIAGNOSTIC_PROBES", None) == 50
          and getattr(module, "_MAX_DIAGNOSTIC_BYTES", None) == 65536
          and bool(rows) and all(1 <= len(row.get("attempts", ())) <= 3 for row in rows)
          and len((json.dumps(diagnostic, indent=1, sort_keys=True) + "\n").encode()) <= 65536)
    return {"name": name, "observations": observations, "failures": failures, "persistence": persistence,
            "result": result, "status": payload.get("status"), "request_count": len(requests)}


def test_chain_probe_observations_do_not_turn_missing_answers_into_unsupported():
    """Twelve frozen maps keep transport/refusal gaps outside unsupported votes."""
    for case in _CHAIN_OBSERVATION_CASES[:12]:
        receipt = _chain_observation_scenario(case)
        check("T076 %s missing answers create no false reliance failure" % case[0], not receipt["failures"])


def test_chain_probe_observed_negatives_and_schema_changes_remain_hard_failures():
    """Nine maps retain real negatives, schema loss, wrong IDs and dropped coverage."""
    for case in _CHAIN_OBSERVATION_CASES[12:21]:
        receipt = _chain_observation_scenario(case)
        check("T076 %s remains a hard contract failure" % case[0],
              receipt["result"] == 1 and receipt["status"] == "red" and bool(receipt["failures"]))


def test_chain_probe_attempt_recovery_keeps_the_fixed_schedule():
    """Seven ordered attempt maps distinguish a negative from a recovered positive."""
    for case in _CHAIN_OBSERVATION_CASES[21:28]:
        receipt = _chain_observation_scenario(case)
        check("T076 %s actual fetch return wins over earlier failed attempts" % case[0],
              receipt["observations"].get("chains-03") == ("confirmed_unsupported" if case[0] in (
                  "C00-negative-transport-transport", "C01-transport-negative-transport",
                  "C02-transport-transport-negative") else "supported"))


def test_chain_probe_diagnostics_preserve_truth_through_status():
    """Four fixed replays retain version1 status, legacy history and persistence."""
    for case in _CHAIN_OBSERVATION_CASES[28:32]:
        receipt = _chain_observation_scenario(case)
        if case[0] == "D02-v1-all-unknown-persistence":
            label = "honeypot.is has been observed within the last 5 recorded days"
            check("T076 five blind days remain below the existing persistence failure",
                  receipt["persistence"].get(5) == [])
            check("T076 six blind days trigger the unchanged source-day persistence guard",
                  receipt["persistence"].get(6) == [label])


def main():
    print("=" * 68)
    print("Upstream contract monitor is still monitoring")
    print("=" * 68)
    for _, fn in sorted((k, v) for k, v in globals().items()
                        if k.startswith("test_")):
        fn()
    print("\n" + "=" * 68)
    print("%d passed, %d failed" % (_PASSED, len(_FAILURES)))
    if _FAILURES:
        for name, detail in _FAILURES:
            print("  - %s  %s" % (name, detail))
        return 1
    print("all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
