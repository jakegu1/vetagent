"""test_http_telemetry.py — the HTTP interface has to be visible to the gate too.

`_record_call` was reachable only from `_handle_mcp`, so every /assess, /liquidity and
/new-pools request was invisible. The 2026-09-18 gate asks whether anyone outside this
project uses the tool, and for fourteen days it answered from one of the two interfaces
the product actually exposes.

That is not an academic gap. An integrator wiring this into a bot reaches for curl or
requests against /assess long before they configure an MCP client, so the surface most
likely to carry a first real user was the surface with no telemetry on it at all.

This file also pins the invariant that makes the whole thing defensible: **the token
address is never recorded**. It is the reason this server cannot identify its callers,
which is a cost the project accepted deliberately, and adding telemetry is exactly the
moment that cost gets quietly paid back by someone in a hurry.

`src/entry.py` imports `workers`, which only exists inside the Cloudflare runtime, so
this stubs it. That is worth doing rather than skipping: a test that cannot run is how
this project shipped a honeypot check that never fired.

Run:  python tests/test_http_telemetry.py
"""

import asyncio
import io
import os
import re
import subprocess
import sys
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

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


def _install_worker_stub():
    """Stand in for the Cloudflare runtime so entry.py can be imported at all."""
    mod = types.ModuleType("workers")

    class Response:
        def __init__(self, body="", headers=None, status=200):
            self.body, self.headers, self.status = body, headers or {}, status

    class WorkerEntrypoint:
        def __init__(self, *a, **k):
            self.env = None

    mod.Response = Response
    mod.WorkerEntrypoint = WorkerEntrypoint
    sys.modules.setdefault("workers", mod)


_install_worker_stub()
import entry  # noqa: E402
import mcp_server  # noqa: E402
import risk  # noqa: E402


class FakeRequest:
    def __init__(self, url, method="GET", headers=None):
        self.url = url
        self.method = method
        self.headers = headers or {"user-agent": "curl/8.0"}
        self.cf = {}


ADDRESS = "0xdAC17F958D2ee523a2206206994597C13D831ec7"


def _routes(recorded):
    """Drive each HTTP route with the engine stubbed, collecting what got recorded."""
    original_record = entry._record
    original_assess = risk.assess
    original_liq = risk.liquidity
    original_pools = risk.new_pools

    def _rec(env, blobs, doubles):
        recorded.append((blobs, doubles))

    async def _assess(address, chain_hint=None, verbose=False):
        return {"address": address, "risk_level": "high", "signals": []}

    async def _liquidity(address, chain_hint=None):
        return {"address": address, "status": "unpriced"}

    async def _pools(chain="solana", limit=10):
        return {"chain": chain, "count": 0, "pools": []}

    entry._record = _rec
    risk.assess, risk.liquidity, risk.new_pools = _assess, _liquidity, _pools
    try:
        w = entry.Default()
        for url in ("https://vetagent.dev/assess/%s?chain=ethereum" % ADDRESS,
                    "https://vetagent.dev/liquidity/%s" % ADDRESS,
                    "https://vetagent.dev/new-pools?chain=base"):
            asyncio.run(w.fetch(FakeRequest(url)))
    finally:
        entry._record = original_record
        risk.assess, risk.liquidity, risk.new_pools = (
            original_assess, original_liq, original_pools)


def test_every_http_route_is_recorded():
    """All three GET routes reach the telemetry, tagged so HTTP is distinguishable."""
    print("\n[http] the other half of the product is visible to the gate")
    recorded = []
    _routes(recorded)

    check("all three routes recorded", len(recorded) == 3,
          "%d recorded: %s" % (len(recorded), [b[1] for b, _ in recorded]))
    if len(recorded) != 3:
        return

    methods = [b[0] for b, _ in recorded]
    tools = [b[1] for b, _ in recorded]
    verdicts = [b[2] for b, _ in recorded]

    check("each is tagged http, not mcp", set(methods) == {"http"}, str(methods))
    check("the tool names match the MCP tool names",
          tools == ["assess_token_risk", "get_token_liquidity", "find_new_hot_pools"],
          str(tools))
    check("the verdict is carried through", verdicts[0] == "high", str(verdicts))
    check("a status counts as a verdict too", verdicts[1] == "unpriced", str(verdicts))
    check("the caller name is recorded", all(b[3] for b, _ in recorded),
          str([b[3] for b, _ in recorded]))


def test_the_token_address_is_never_recorded():
    """The invariant that makes the rest of this defensible.

    This server records no addresses, no token queries and no identities. That is why it
    cannot tell who is calling it -- a cost accepted on purpose -- and adding telemetry
    is precisely the moment somebody in a hurry pays it back.
    """
    print("\n[http] telemetry must not learn what anyone asked about")
    recorded = []
    _routes(recorded)
    for blobs, _ in recorded:
        joined = " ".join(str(b) for b in blobs)
        check("no address in %r" % (blobs[1],),
              ADDRESS.lower() not in joined.lower(), joined[:120])
        check("no URL in %r" % (blobs[1],),
              "vetagent.dev" not in joined and "http://" not in joined
              and "https://" not in joined, joined[:120])


def test_an_unknown_records_why_without_recording_what():
    """Production answered unknown to 187 of 460 calls in a week, and nothing recorded why.

    The telemetry kept method, tool, verdict, client and country, so "the extra half is
    429s" (2026-09-15 numbers audit) and "the key will fix it" were both arguments. W35
    records the reason class of an `unknown` -- its `unknown_kind`, and per critical
    dimension which upstream answered what -- built from a fixed vocabulary, so no
    upstream text, and therefore no address, can ride along.
    """
    print("\n[http] an unknown records why, from a fixed vocabulary")
    recorded = []
    original_record, original_assess = entry._record, risk.assess

    def _rec(env, blobs, doubles):
        recorded.append(blobs)

    answers = {
        "infra": {"address": ADDRESS, "risk_level": "unknown", "unknown_kind": "infrastructure",
                  "signals": [], "evidence": {"data_gaps": [
                      {"dimension": "liquidity", "source": "dexscreener",
                       "reason": "upstream request failed (dexscreener 429, geckoterminal 429)"},
                      {"dimension": "sellability", "source": "honeypot.is",
                       "reason": "simulation failed: execution reverted at %s" % ADDRESS}]}},
        "coverage": {"address": ADDRESS, "risk_level": "unknown", "unknown_kind": "coverage",
                     "signals": [], "evidence": {"data_gaps": [
                         {"dimension": "sellability", "source": "honeypot.is",
                          "reason": "the sell simulator has no record of this token"},
                         {"dimension": "liquidity", "source": "dexscreener",
                          "reason": "no pool's depth is priced in an asset we can verify"}]}},
        "low": {"address": ADDRESS, "risk_level": "low", "signals": [], "evidence": {}},
    }
    which = {"k": "infra"}

    async def _assess(address, chain_hint=None, verbose=False):
        return answers[which["k"]]

    entry._record, risk.assess = _rec, _assess
    try:
        w = entry.Default()
        for k in ("infra", "coverage", "low"):
            which["k"] = k
            asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/assess/%s" % ADDRESS)))
    finally:
        entry._record, risk.assess = original_record, original_assess

    whys = [b[5] if len(b) > 5 else None for b in recorded]
    check("three answers recorded", len(whys) == 3, str(recorded))
    if len(whys) == 3:
        check("an infrastructure unknown names the upstreams and what they answered",
              whys[0] == "infrastructure|liquidity:dexscreener 429,geckoterminal 429"
                         "|sellability:simulation failed", str(whys[0]))
        check("a coverage unknown names the gap classes",
              whys[1] == "coverage|liquidity:unpriced|sellability:no record", str(whys[1]))
        check("an answer that is not unknown records no reason", whys[2] == "", str(whys[2]))
        check("and the reason never carries the address, even when the upstream text did",
              all(ADDRESS.lower() not in str(x).lower() for x in whys), str(whys))


def test_an_unconfirmed_absence_is_named_as_one():
    """W58's reason must be countable in production, whatever status came with it.

    `_gap_tags` labels an "upstream request failed" reason by its HTTP statuses and only
    otherwise by phrase, so the `unconfirmed` class W58 added was reachable only by a
    failure with no status at all: a 429 from the fallback read `liquidity:geckoterminal
    429`, the same words a plain outage uses (E14 review, 2026-09-22). The case is named
    now, and keeps its statuses.
    """
    print("\n[http] an unconfirmed absence is recorded as unconfirmed")
    reason = ("upstream request failed: DexScreener lists no pair, and the fallback that "
              "would confirm it did not answer")

    def why(detail):
        return entry._why_unknown({"risk_level": "unknown", "unknown_kind": "infrastructure",
                                   "evidence": {"data_gaps": [
                                       {"dimension": "liquidity", "reason": reason + detail}]}})
    check("with a status: named, and the status kept",
          why(" (geckoterminal 429)") == "infrastructure|liquidity:unconfirmed geckoterminal 429",
          why(" (geckoterminal 429)"))
    check("with none (a timeout): named",
          why("") == "infrastructure|liquidity:unconfirmed", why(""))
    plain = entry._why_unknown({"risk_level": "unknown", "unknown_kind": "infrastructure",
                                "evidence": {"data_gaps": [
                                    {"dimension": "liquidity",
                                     "reason": "upstream request failed (dexscreener 429, "
                                               "geckoterminal 429)"}]}})
    check("and a plain outage is not called unconfirmed",
          plain == "infrastructure|liquidity:dexscreener 429,geckoterminal 429", plain)


def test_a_high_records_why_without_recording_what():
    """`high` is the verdict our own failure can turn against someone else's token, and
    until 2026-09-22 it was the one recorded as a bare count.

    BACKLOG W58: DexScreener empty, the fallback unasked, and on a hinted chain the no-trace
    escalation made our outage `high` 70. Nothing in production could have said how often,
    because the reason field was filled only for `unknown`. It is now filled for `high` too,
    from the same fixed vocabulary plus the driver's category -- never its name or message,
    which carry figures and could carry an address.
    """
    print("\n[http] a high records why, from the same fixed vocabulary")
    recorded = []
    original_record, original_assess = entry._record, risk.assess

    def _rec(env, blobs, doubles):
        recorded.append(blobs)

    no_trace = {"dimension": "liquidity", "source": "dexscreener",
                "reason": "about the token: no trading pair found"}
    no_record = {"dimension": "sellability", "source": "honeypot.is",
                 "reason": "about the token: the sell simulator has no record of %s" % ADDRESS}
    answers = [
        {"risk_level": "high", "signals": [], "evidence": {"data_gaps": [no_trace, no_record]},
         "driver": {"name": "Nothing about this token can be verified", "category": "no_liquidity"}},
        {"risk_level": "high", "signals": [], "evidence": {"data_gaps": []},
         "driver": {"name": "Deployer %s rugged before" % ADDRESS, "category": "honeypot"}},
        {"risk_level": "high", "signals": [], "evidence": {"data_gaps": []},
         "driver": {"name": "x", "category": "honeypot %s" % ADDRESS}},
        {"risk_level": "high", "signals": [], "evidence": {"data_gaps": []}, "driver": None},
        {"risk_level": "medium", "signals": [], "evidence": {"data_gaps": [no_trace]},
         "driver": {"name": "Thin liquidity", "category": "liquidity"}},
    ]
    at = {"i": 0}

    async def _assess(address, chain_hint=None, verbose=False):
        return dict(answers[at["i"]], address=ADDRESS)

    entry._record, risk.assess = _rec, _assess
    try:
        w = entry.Default()
        for i in range(len(answers)):
            at["i"] = i
            asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/assess/%s" % ADDRESS)))
    finally:
        entry._record, risk.assess = original_record, original_assess

    whys = [b[5] if len(b) > 5 else None for b in recorded]
    check("five answers recorded", len(whys) == len(answers), str(recorded))
    if len(whys) == len(answers):
        check("a no-trace high names its driver's category and its gap classes",
              whys[0] == "driver=no_liquidity|liquidity:no pair|sellability:no record",
              str(whys[0]))
        check("a driver contributes its category, never its name",
              whys[1] == "driver=honeypot", str(whys[1]))
        check("a category that is not a plain word is recorded as `other`",
              whys[2] == "driver=other", str(whys[2]))
        check("a high with no driver says so", whys[3] == "driver=none", str(whys[3]))
        check("a medium still records no reason", whys[4] == "", str(whys[4]))
        check("and no reason carries the address, wherever the answer put it",
              all(ADDRESS.lower() not in str(x).lower() for x in whys), str(whys))


class FakeCf:
    """What `request.cf` actually is: a JsProxy of a plain JS object.

    Attribute access only. No `.get`, no `__getitem__`, no mapping protocol -- which is
    precisely why `(cf or {}).get("country")` raised AttributeError on every request the
    service ever served, and why the bare `except` turned all 3,414 rows into "??".
    """

    def __init__(self, country="US"):
        self.country = country
        self.colo = "SIN"


def test_country_reads_a_jsproxy_not_a_dict():
    """The discriminator the gate wrote off as unavailable was available all along.

    STRATEGY §8 records "the country filter has never excluded a single row ... it has
    been inert since it was written", and the gate was re-argued three times around that
    absence. It was not Cloudflare withholding the field. It was one `.get`.
    """
    print("\n[http] request.cf is attribute-access, and it always was")
    r = FakeRequest("https://vetagent.dev/assess/%s" % ADDRESS)
    r.cf = FakeCf("SG")
    check("a JsProxy-shaped cf yields the country", entry._country(r) == "SG",
          entry._country(r))

    check("the old expression is what failed",
          not hasattr(FakeCf("SG"), "get"),
          "if cf grows a .get, this test stops proving anything")

    r.cf = {"country": "US"}
    check("a plain dict still works, so tests and production agree",
          entry._country(r) == "US", entry._country(r))

    r.cf = None
    check("no cf is still '??', not a crash", entry._country(r) == "??")

    r.cf = FakeCf(None)
    check("cf without a country is '??'", entry._country(r) == "??")


def test_a_caller_can_name_itself_on_every_request():
    """`clientInfo` labels the handshake. The gate counts the tool call.

    `declared_client()` reads a contextvar set while handling `initialize`. No session id
    is issued, so the `tools/call` that follows is a different request in a different
    context and the contextvar is back at its default. R15 claimed this field
    "de-mushes 370 requests"; it de-mushes handshakes, which `tool_callers()` discards.
    A header travels with every request and needs no session.
    """
    print("\n[http] the row the gate counts is the row that must carry a name")
    r = FakeRequest(
        "https://vetagent.dev/assess/%s" % ADDRESS,
        headers={"user-agent": "Mozilla/5.0", "x-mcp-client": "Acme-Bot"})
    check("the header wins over the User-Agent",
          entry._caller_id(r) == "acme-bot", entry._caller_id(r))

    plain = FakeRequest("https://vetagent.dev/assess/%s" % ADDRESS,
                        headers={"user-agent": "Mozilla/5.0"})
    check("without it we still fall back, so nothing is lost",
          entry._caller_id(plain) == "mozilla", entry._caller_id(plain))

    check("the header is allowed cross-origin, or a browser blocks the caller trying",
          "x-mcp-client" in entry._CORS["access-control-allow-headers"])

    landing = asyncio.run(entry.Default().fetch(FakeRequest("https://vetagent.dev/"))).body
    check("our own demo button sends it, so browser clicks stop hiding in 'mozilla'",
          "X-MCP-Client" in landing and "vetagent-landing-demo" in landing)
    # The page used to call run() on load, so every visit -- crawlers that execute JS
    # included -- sent one live assessment of the demo token. Those rows are counted in the
    # production unknown rate (only the CI smoke client is excluded), and the demo token is
    # usually `unknown`: our own page was inflating the figure the scorecard publishes as
    # "live", and greeting each visitor with a verdict nobody asked for (2026-09-18 pre-post
    # review). The call now happens only on a click.
    script = landing[landing.rindex("<script>"):]
    body_end = script.rindex("})();")
    tail = script[:body_end].rstrip().splitlines()[-1].strip()
    check("the demo does not run until someone asks it to",
          tail != "run();", "the script ends by calling run() on page load")


def test_online_checker_replays_the_four_levels_and_scopes_its_recommendation():
    import json
    response = asyncio.run(entry.Default().fetch(FakeRequest("https://vetagent.dev/honeypot-check")))
    check("online checker returns HTML", response.status == 200, str(response.status))
    runner = os.path.join(ROOT, "tests", "fixtures", "landing_trial_contract.cjs")
    with open(os.path.join(ROOT, "tests", "fixtures", "homepage_assessment_cases.json"),
              encoding="utf-8") as handle:
        recorded = json.load(handle)
    result = subprocess.run(["node", runner], input=json.dumps(
        {"html": response.body, "surface": "honeypot-check", "recorded": recorded}),
        capture_output=True, text=True)
    check("online checker renders the actual API levels, network scope and next step",
          result.returncode == 0, result.stdout + result.stderr)


def test_landing_trial_runs_the_served_script_with_request_scope():
    """Replay the actual page, not a rewritten copy of its request logic."""
    import json
    from test_mcp import _T123_DEX, _t121_zero_assessment, _t123_fallback_scan
    with open(os.path.join(ROOT, "tests", "fixtures", "homepage_assessment_cases.json"), encoding="utf-8") as handle:
        recorded = json.load(handle)
    gaps = {
        "no_record": [{"dimension": "sellability", "source": "honeypot.is",
            "reason": "about the token: the sell simulator has no record of this token"}],
        "unsupported": [{"dimension": "sellability", "source": "honeypot.is",
            "reason": "our coverage gap: the sell simulator does not cover polygon"}],
        "outage": [{"dimension": "sellability", "source": "honeypot.is",
            "reason": "upstream request failed (honeypot.is 503)"}],
        "non_sell": [{"dimension": "liquidity", "source": "quote_prices", "reason": risk._UNBACKED_REASON}],
    }
    gaps["mixed"] = gaps["no_record"] + [{"dimension": "liquidity", "source": "dexscreener",
        "reason": "upstream request failed (dexscreener 429)"}]
    controls = {}
    for name, missing in gaps.items():
        controls[name] = risk._finalize("0x" + "ab" * 20,
            [risk._sig("warn", "Check incomplete", "Evidence missing", "sellability"),
             risk._sig("ok", "Observed contract", "Contract observation available", "contract")],
            {"chain_searched": "polygon" if name == "unsupported" else "ethereum"}, missing)
    controls["t114_outage"] = asyncio.run(_t114_assessment("MCP", 429, verbose=False))[0]
    controls["t121_zero"], _, _ = _t121_zero_assessment()
    controls["t121_aggregate"], _, _ = _t121_zero_assessment("two pools")
    controls["t121_no_simulation"], _, _ = _t121_zero_assessment("no simulation")
    controls["t123_venue"], *_ = _t123_fallback_scan(
        "assess_token_risk", dex_relation={"data": {"id": _T123_DEX, "type": "dex"}})
    landing = asyncio.run(entry.Default().fetch(FakeRequest("https://vetagent.dev/"))).body
    runner = os.path.join(ROOT, "tests", "fixtures", "landing_trial_contract.cjs")
    result = subprocess.run(["node", runner], input=json.dumps({"html": landing, "recorded": recorded,
                            "controls": controls}), encoding="utf-8",
                            capture_output=True, timeout=30)
    print(result.stdout)
    check("served trial preserves submitted asset, network and latest request",
          result.returncode == 0, result.stdout + result.stderr)


def test_landing_liquidity_recheck_roundtrips_actual_mcp_results_in_the_served_script():
    import json
    from unittest.mock import AsyncMock, patch
    import mcp_server
    import risk
    from test_mcp import _T123_DEX, _t119_curve_archive, _t120_balancer_rows, _t123_fallback_scan
    with open(os.path.join(ROOT, "tests", "fixtures", "liquidity_recheck.json"), encoding="utf-8") as handle:
        readings = json.load(handle)

    def replay(market_readings):
        replies, context = [], []
        for reading in market_readings:
            with patch.object(risk, "liquidity", AsyncMock(return_value=reading)):
                reply = asyncio.run(mcp_server.handle_mcp_request({"jsonrpc": "2.0", "id": 1,
                    "method": "tools/call", "params": {"name": "get_token_liquidity", "arguments": {
                        "address": reading["address"], "chain_hint": reading.get("best_pair_chain", "base"),
                        "comparison_context": context}}}))
            replies.append(reply)
            context = reply["result"].get("structuredContent", {}).get("comparison_context", [])
        return replies

    precision_readings = [
        dict(readings[0], liquidity_usd=amount, status=status, checked_at="2026-11-19T17:00:%02dZ" % index)
        for index, (amount, status) in enumerate(((0.102263, "ok"), (0.104263, "ok"), (0.004, "ok"),
                                                 (0.002, "ok"), (0.002, "ok"), (0, "drained"),
                                                 (None, "unpriced"), (0, "drained"), (0.002, "ok"),
                                                 (0, "not_found"), (0, "drained")))
    ]
    for key in ("source", "best_pair_address", "best_pair_chain"):
        precision_readings[-1].pop(key)
    token, _, _, _, _, curve = _t119_curve_archive()
    curve_readings = [
        {"address": token, "best_pair_chain": "ethereum", "source": "dexscreener", "status": status,
         "best_pair_market_id": curve["pairAddress"], "liquidity_usd": amount,
         "checked_at": "2026-11-27T03:%02d:00Z" % (2 * index)}
        for index, (status, amount) in enumerate((("ok", 122443000), ("ok", 122443000),
                                                 ("drained", 0), ("drained", 0)))
    ]
    token, first, second = _t120_balancer_rows()
    balancer_readings = [
        {"address": token, "best_pair_chain": "ethereum", "source": "dexscreener", "status": status,
         "best_pair_dex": "balancer", "best_pair_market_id": market["pairAddress"], "liquidity_usd": amount,
         "checked_at": "2026-11-28T03:%02d:00Z" % (2 * index)}
        for index, (market, status, amount) in enumerate(((first, "ok", 19952), (second, "unpriced", None),
                                                        (first, "unpriced", None), (first, "ok", 23265)))
    ]
    activity_start = dict(balancer_readings[0], trade_activity={"trades_last_1h": 4, "trades_prior_5h": 0})
    activity_end = dict(activity_start, source="coingecko", best_pair_dex="geckoterminal",
                        best_pair_address="0x" + "ac" * 32, liquidity_usd=1207330,
                        checked_at="2026-11-28T03:04:00Z", market_retrieved_at="2026-11-28T03:04:00Z",
                        liquidity_reserve_check="not_checkable",
                        trade_activity={"trades_last_1h": 11, "trades_prior_5h": 17})
    activity_end.pop("best_pair_market_id")
    activity_stale = dict(activity_end, checked_at="2026-11-28T03:06:00Z",
                          served_stale=[{"source": "api.coingecko.com", "age_seconds": 120}])
    activity_zero = dict(readings[0], liquidity_usd=19930100, liquidity_reserve_check="not_checkable",
                         trade_activity={"trades_last_1h": 0, "trades_prior_5h": 0})
    venue_reply, *_ = _t123_fallback_scan(dex_relation={"data": {"id": _T123_DEX, "type": "dex"}})
    limited = asyncio.run(_t115_liquidity("MCP", "chain rate limited"))[0]
    landing = asyncio.run(entry.Default().fetch(FakeRequest("https://vetagent.dev/"))).body
    runner = os.path.join(ROOT, "tests", "fixtures", "liquidity_recheck_contract.cjs")
    result = subprocess.run(["node", runner], input=json.dumps({"html": landing, "replies": replay(readings),
                            "precision_replies": replay(precision_readings), "curve_replies": replay(curve_readings),
                            "balancer_replies": replay(balancer_readings),
                            "balancer_unpriced_replies": replay([dict(balancer_readings[0], status="unpriced",
                                liquidity_usd=None), *balancer_readings[1:3]]),
                            "balancer_recovery_replies": replay([balancer_readings[i] for i in (0, 2, 3)]),
                            "activity_replies": replay([activity_start, activity_end, activity_stale, activity_zero]),
                            "venue_reply": {"result": {"structuredContent": venue_reply}},
                            "limited_reply": {"result": {"structuredContent": limited}}}),
                            encoding="utf-8", capture_output=True, timeout=30)
    print(result.stdout)
    check("served liquidity recheck uses real MCP context and bounded browser-only history",
          result.returncode == 0, result.stdout + result.stderr)
    check("public privacy explains local observations, scoped return, clearing and server nonretention",
          all(text in entry._PRIVACY_HTML for text in ("eight compact", "local storage", "current token",
              "Other token observations", "Clear saved observations", "does not store or log this")))


def test_a_call_from_our_own_page_is_ours_even_with_stale_javascript():
    """The demo button's own header is not enough, because the page can be cached.

    The worker sets Cache-Control: no-cache on the landing page and the custom domain
    strips it -- verified against vetagent.dev and the workers.dev fallback on
    2026-09-07, where only the workers.dev origin returns the header. So a visitor can
    hold a copy of the page from before the tag shipped and keep arriving as an anonymous
    browser. That bucket is what put a YES on the 09-18 gate.

    Origin and Referer are set by the browser, not by our JavaScript, so they are true of
    a cached page too.
    """
    print("\n[http] a click on our own page is ours however old the page is")
    for name in ("origin", "referer"):
        for host in ("https://vetagent.dev", "https://www.vetagent.dev/",
                     "https://vetagent.some-account.workers.dev/index.html"):
            r = FakeRequest("https://vetagent.dev/mcp", method="POST",
                            headers={"user-agent": "Mozilla/5.0", name: host})
            check("%s %s -> the landing demo" % (name, host),
                  entry._caller_id(r) == entry.LANDING_CLIENT, entry._caller_id(r))

    # Narrow on purpose: an integrator's own web app must not be mislabelled as ours.
    other = FakeRequest("https://vetagent.dev/mcp", method="POST",
                        headers={"user-agent": "Mozilla/5.0",
                                 "origin": "https://someones-trading-app.example"})
    check("somebody else's page is not ours", entry._caller_id(other) == "mozilla",
          entry._caller_id(other))

    lookalike = FakeRequest("https://vetagent.dev/mcp", method="POST",
                            headers={"user-agent": "Mozilla/5.0",
                                     "origin": "https://vetagent.dev.evil.example"})
    check("and neither is a host that merely starts the same",
          entry._caller_id(lookalike) == "mozilla", entry._caller_id(lookalike))

    # An explicit header still wins, so a real client can always name itself.
    named = FakeRequest("https://vetagent.dev/mcp", method="POST",
                        headers={"user-agent": "Mozilla/5.0",
                                 "origin": "https://vetagent.dev",
                                 "x-mcp-client": "acme-bot"})
    check("an explicit name still wins over the origin guess",
          entry._caller_id(named) == "acme-bot", entry._caller_id(named))


def _mcp(body, recorded, result=None):
    """Drive _handle_mcp with the MCP layer stubbed, collecting what got recorded."""
    original_record = entry._record
    original_handle = mcp_server.handle_mcp_request

    def _rec(env, blobs, doubles):
        recorded.append(blobs)

    async def _handle(msg):
        return result if result is not None else {
            "jsonrpc": "2.0", "id": msg.get("id"),
            "result": {"structuredContent": {"risk_level": "high"}}}

    class Req(FakeRequest):
        async def json(self):
            return body

    entry._record = _rec
    mcp_server.handle_mcp_request = _handle
    try:
        w = entry.Default()
        asyncio.run(w.fetch(Req("https://vetagent.dev/mcp", method="POST")))
    finally:
        entry._record = original_record
        mcp_server.handle_mcp_request = original_handle


def test_a_batched_tool_call_is_still_a_tool_call():
    """The batch branch returned before reaching the recording block.

    JSON-RPC batching is what an integration reaches for the moment it has more than one
    token to check -- so the invisible path was, again, the one a real user is most
    likely to be on.
    """
    print("\n[http] batched calls were invisible to the gate")
    recorded = []
    _mcp([{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "assess_token_risk", "arguments": {"address": ADDRESS}}},
          {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
           "params": {"name": "get_token_liquidity", "arguments": {"address": ADDRESS}}}],
         recorded)
    check("both messages in the batch are recorded", len(recorded) == 2,
          str(recorded))
    if len(recorded) == 2:
        check("with their own tool names",
              [b[1] for b in recorded]
              == ["assess_token_risk", "get_token_liquidity"],
              str([b[1] for b in recorded]))
        check("and no address leaks through the batch path either",
              ADDRESS.lower() not in " ".join(str(b) for r in recorded
                                              for b in r).lower())


def test_an_unnamed_tool_call_is_not_tool_use():
    """`tool` was recorded as "?" for a malformed tools/call, which then sat in the
    gate's evidence looking exactly like a real one."""
    print("\n[http] a malformed call is not evidence of use")
    recorded = []
    _mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {}}, recorded)
    check("one row recorded", len(recorded) == 1, str(recorded))
    if recorded:
        check("the tool is empty, not '?'", recorded[0][1] == "",
              repr(recorded[0][1]))


def test_privacy_names_every_third_party_that_receives_the_address():
    """The privacy page lists who gets the token address. The list has to be the real one.

    It named four recipients -- DexScreener, GeckoTerminal, honeypot.is, RugCheck -- and
    read as exhaustive. It was not: `_CHAIN_RPC` in src/risk.py sends `eth_getCode` to
    rpc.mevblocker.io, mainnet.base.org or bsc-dataseed.bnbchain.org on every EVM
    assessment, so three third parties had been receiving the most sensitive field this
    service handles, undisclosed, since the owner-powers check shipped.

    A privacy page is a promise, and this one was quietly incomplete rather than wrong in
    a way anyone would notice. So the list is generated-adjacent now: every host the engine
    can contact must appear on the page, and adding an upstream without disclosing it fails
    the build.
    """
    print("\n[privacy] the disclosed recipients are the actual recipients")
    risk_src = io.open(os.path.join(ROOT, "src", "risk.py"), encoding="utf-8").read()
    hosts = set(re.findall(r"https://([a-zA-Z0-9.-]+)", risk_src))
    # Not a real destination: the internal marker for the bytecode cache namespace.
    hosts = {h for h in hosts if not h.endswith(".vetagent.internal")}
    check("found the engine's outbound hosts", len(hosts) >= 4, str(sorted(hosts)))

    privacy = entry._PRIVACY_HTML
    for host in sorted(hosts):
        # The page may name the vendor rather than the hostname, so accept either the
        # host itself or its second-level label (dexscreener, geckoterminal, rugcheck).
        label = host.split(".")[-2] if host.count(".") >= 2 else host.split(".")[0]
        named = host in privacy or label.lower() in privacy.lower()
        check("privacy names %s" % host, named,
              "the engine sends the token address here and the page does not say so")


def test_a_failed_http_call_is_still_recorded():
    """A caller whose HTTP calls all error was invisible to the gate. MCP's were not.

    `risk.assess(...)` is awaited inside the argument list of `_record_http`, so a raise
    meant `_record_http` was never reached and the outer handler returned 400 or 500
    having written nothing. The MCP path records its errors through `_record_call`. So
    the 2026-09-18 gate -- which asks whether anyone outside this project uses the tool --
    could not see a caller who was using it and failing, on the interface an integrator
    reaches for first. 9.3% of requests in the last window were errors.

    Rows not written today cannot be recovered later, which is why this could not wait.

    The verdict stays empty: an error is not a verdict, and `gate_verdict` requires a
    real one. This makes a failing caller visible without letting failures qualify.
    """
    print("\n[http] a call that fails is still a call")
    recorded = []
    original_record = entry._record
    original_assess, original_pools = risk.assess, risk.new_pools

    async def _boom(*a, **k):
        raise RuntimeError("upstream on fire")

    async def _bad_input(*a, **k):
        raise ValueError("Invalid chain name")

    entry._record = lambda env, blobs, doubles: recorded.append((blobs, doubles))
    risk.assess, risk.new_pools = _boom, _bad_input
    try:
        w = entry.Default()
        asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/assess/%s" % ADDRESS)))
        asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/new-pools?chain=../etc")))
    finally:
        entry._record = original_record
        risk.assess, risk.new_pools = original_assess, original_pools

    check("both failures were recorded", len(recorded) == 2, str(recorded))
    if len(recorded) != 2:
        return
    tools = [b[1] for b, _ in recorded]
    check("a 500 names the tool it failed in", tools[0] == "assess_token_risk", str(tools))
    check("a 400 names it too", tools[1] == "find_new_hot_pools", str(tools))
    for blobs, doubles in recorded:
        check("it is tagged as an error", doubles[1] == 1.0, str(doubles))
        check("the verdict stays empty, so a failure cannot qualify as one",
              blobs[2] == "", repr(blobs[2]))
        check("the caller is still identified", bool(blobs[3]), str(blobs))
        check("and no address rode along", ADDRESS.lower() not in " ".join(blobs).lower())

    # A path that never reached a tool is not a failed tool call.
    recorded[:] = []
    entry._record = lambda env, blobs, doubles: recorded.append((blobs, doubles))
    try:
        r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/nope")))
        check("a 404 is not recorded as a tool call", not recorded, str(recorded))
        check("and it is still a 404", r.status == 404, str(r.status))
    finally:
        entry._record = original_record


def test_the_pages_a_directory_asks_for_exist():
    """Directories want a privacy URL and a terms URL. Both have to actually resolve.

    A submission is rejected on a 404 as surely as on a bad answer, and there is no way
    to notice a missing static route from inside the code that does not serve it.
    """
    print("\n[pages] /privacy and /terms answer")
    w = entry.Default()
    privacy_terms = ("Privacy", "eth_getCode", "eth_call", "total supply", "selected pool",
                     "zero address", "dead address")
    for path, required in (("/privacy", privacy_terms), ("/terms", ("Terms of use",))):
        r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev" + path)))
        check("%s returns 200" % path, r.status == 200, str(r.status))
        body = " ".join(r.body.split())
        missing = [term for term in required if term not in body]
        check("%s includes its required disclosures" % path, not missing, str(missing))
    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/terms")))
    check("terms states the liability limit", "no warranty" in r.body.lower())
    check("terms repeats that unknown is not low",
          "not a low-risk result" in r.body)
    check("terms does not claim to be advice",
          "not financial advice" in r.body.lower())


def test_dead_outcome_copy_describes_assessed_pool_liquidity_without_promising_sales():
    import json
    import re

    worker = entry.Default()
    landing = asyncio.run(worker.fetch(FakeRequest("https://vetagent.dev/")))
    scripts = re.finditer(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', landing.body, re.S)
    structured = next(script for script in scripts if json.loads(script[1])["@type"] == "FAQPage")
    faq = next(question["acceptedAnswer"]["text"]
               for question in json.loads(structured[1])["mainEntity"] if "accurate" in question["name"].lower())
    visible = landing.body[:structured.start()] + landing.body[structured.end():]
    surfaces = {"visible FAQ": visible, "FAQPage": faq}
    for path in ("/llms.txt", "/llms-full.txt"):
        response = asyncio.run(worker.fetch(FakeRequest("https://vetagent.dev" + path)))
        check(path + " still returns its public representation", response.status == 200)
        surfaces[path] = response.body
    for name, body in surfaces.items():
        text = " ".join(body.lower().split())
        check(name + " reports historical price and volume and scopes selling evidence",
              "price and volume" in text and "wallet" in text and "amount" in text
              and all(phrase not in text for phrase in ("positions can still be sold", "liquidity can still be sold",
                                                        "confirmed-dead tokens", "project died")))
        if name != "FAQPage":
            check(name + " attributes counted liquidity to assessed pools",
                  re.search(r"\b\d+ of the \d+\b[^.]*\$5,000[^.]*assessed pool", text) is not None)


def test_public_plaintext_http_leads_to_its_https_canonical():
    worker = entry.Default()
    canonical = "https://vetagent.dev/"
    for method, suffix in (("GET", ""), ("HEAD", ""), ("GET", "?ref=a%2Fb&tag=x&tag=y&empty=")):
        response = asyncio.run(worker.fetch(FakeRequest("http://vetagent.dev/" + suffix, method)))
        location = response.headers.get("location")
        check("HTTP homepage %s %r permanently redirects to the matching HTTPS URL" % (method, suffix),
              response.status == 308 and location == canonical + suffix,
              "status=%s location=%r" % (response.status, location))
        if location == canonical + suffix:
            landing = asyncio.run(worker.fetch(FakeRequest(location, method)))
            check("HTTPS destination serves the homepage in one hop for %s %r" % (method, suffix),
                  landing.status == 200 and
                  (method == "HEAD" or '<link rel="canonical" href="%s">' % canonical in landing.body))

    for path in ("/api", "/unknown", "/method", "/honeypot-check",
                 "/tools/find-new-hot-pools", "/llms.txt", "/llms-full.txt",
                 "/privacy", "/terms"):
        for method in ("GET", "HEAD"):
            url = "http://vetagent.dev" + path
            response = asyncio.run(worker.fetch(FakeRequest(url, method)))
            location = response.headers.get("location")
            check("HTTP %s %s permanently redirects to the matching HTTPS URL" % (method, path),
                  response.status == 308 and location == "https://vetagent.dev" + path,
                  "status=%s location=%r" % (response.status, location))

    response = asyncio.run(worker.fetch(FakeRequest("http://vetagent.dev/api;v?ref=a%2Fb&tag=x&tag=y&empty=", "GET")))
    check("the non-homepage redirect keeps the query string",
          response.headers.get("location") == "https://vetagent.dev/api;v?ref=a%2Fb&tag=x&tag=y&empty=",
          str(response.headers.get("location")))

    for url, method, status in (("http://preview.example/", "GET", 200),
                                ("http://vetagent.dev/", "POST", 200),
                                ("http://vetagent.dev/", "OPTIONS", 204)):
        response = asyncio.run(worker.fetch(FakeRequest(url, method)))
        check("%s %s keeps its existing response" % (method, url),
              response.status == status and "location" not in response.headers)


def test_search_engines_are_told_what_to_index():
    """The site was not in the search index at all, and nothing told an engine it existed.

    GEO baseline, 2026-09-15: `site:vetagent.dev` returned no results, and vetagent.dev
    appeared in none of fifteen result lists -- VetAgent was found only through directory and
    GitHub pages. There was no sitemap (404), robots.txt was Cloudflare's managed preamble with
    no Sitemap line, and no engine had been pinged. A sitemap only helps if every URL in it
    resolves, so each one is fetched here; and IndexNow only accepts a submission if the key
    file on the host says exactly the key that was submitted.
    """
    print("\n[seo] sitemap, robots.txt and the IndexNow key agree with each other")
    w = entry.Default()
    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/sitemap.xml")))
    check("/sitemap.xml returns 200", r.status == 200, str(r.status))
    check("  as XML", "xml" in (r.headers or {}).get("content-type", ""), str(r.headers))
    urls = re.findall(r"<loc>([^<]+)</loc>", r.body or "")
    check("  listing the landing page and the reference pages",
          {"https://vetagent.dev/", "https://vetagent.dev/llms.txt", "https://vetagent.dev/privacy",
           "https://vetagent.dev/terms"} <= set(urls), str(urls))
    for u in urls:
        rr = asyncio.run(w.fetch(FakeRequest(u)))
        check("  %s resolves" % u, rr.status == 200, str(rr.status))

    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/robots.txt")))
    check("/robots.txt names the sitemap", r.status == 200
          and "Sitemap: https://vetagent.dev/sitemap.xml" in (r.body or ""), (r.body or "")[:120])
    check("  and blocks nobody", not re.search(r"^Disallow:\s*/\s*$", r.body or "", re.M), r.body)

    key = entry.INDEXNOW_KEY
    check("the IndexNow key is a valid key", bool(re.fullmatch(r"[a-zA-Z0-9-]{8,128}", key)), key)
    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/%s.txt" % key)))
    check("  and its key file answers with exactly the key", r.status == 200
          and (r.body or "").strip() == key, "%s %r" % (r.status, (r.body or "")[:40]))
    wf = io.open(os.path.join(ROOT, ".github", "workflows", "deploy.yml"), encoding="utf-8").read()
    check("the deploy pings IndexNow with that same key", "api.indexnow.org" in wf and key in wf,
          "deploy.yml does not submit, or submits a different key")


def test_each_reference_page_can_be_indexed_cited_and_shared():
    """One landing page answered no specific question, and a shared link showed no card.

    GEO baseline 2026-09-15: crawlers were reaching the site (the zone logs show Googlebot,
    bingbot, OAI-SearchBot, ClaudeBot and GPTBot getting 200), yet vetagent.dev appeared in
    none of fifteen search result lists -- nothing on it matched a question an agent developer
    types. And links carried no og:image or twitter:card. Each reference page must be
    reachable, in the sitemap, self-describing to a crawler, and shareable.
    """
    print("\n[seo] reference pages, share card, llms-full.txt")
    import json
    import struct
    w = entry.Default()
    sitemap = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/sitemap.xml"))).body or ""
    for path in ("/api", "/unknown", "/method", "/honeypot-check"):
        r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev" + path)))
        body = r.body or ""
        check("%s returns 200 HTML" % path, r.status == 200
              and "text/html" in (r.headers or {}).get("content-type", ""), str(r.status))
        check("  %s has one title and a description" % path, body.count("<title>") == 1
              and '<meta name="description"' in body)
        check("  %s is canonical to itself" % path,
              '<link rel="canonical" href="https://vetagent.dev%s">' % path in body)
        check("  %s carries a share card" % path, 'property="og:image"' in body
              and 'name="twitter:card" content="summary_large_image"' in body)
        check("  %s has structured data" % path, "application/ld+json" in body)
        check("  %s is in the sitemap" % path, "<loc>https://vetagent.dev%s</loc>" % path in sitemap)

    landing = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/"))).body or ""
    check("the landing page carries the share card too", 'property="og:image"' in landing
          and 'name="twitter:card"' in landing)
    check("  and links the reference pages", all('href="%s"' % p in landing
                                                 for p in ("/api", "/unknown", "/method")))

    for path in ("/", "/privacy", "/terms", *entry.pages.PAGES):
        page = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev" + path))).body or ""
        check("%s has the same accessible light/dark brand in navigation and footer" % path,
              page.count('srcset="/brand/lockup-on-dark.svg"') == 2
              and page.count('src="/brand/lockup-on-light.svg"') == 2
              and page.count('alt="VetAgent"') == 2)
        check("%s links the shared palette, icons and app manifest" % path,
              all('href="%s"' % url in page for url in ("/brand/tokens.css", "/favicon.svg",
                                                        "/apple-touch-icon.png", "/site.webmanifest")))
    manifest = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/site.webmanifest")))
    check("app manifest identifies VetAgent and supplies two home screen icons",
          manifest.status == 200 and manifest.headers["content-type"].startswith("application/manifest+json")
          and {i["sizes"] for i in json.loads(manifest.body)["icons"]} == {"192x192", "512x512"})
    for url, mime in (("/favicon.ico", "image/"), ("/favicon.svg", "image/svg+xml"),
                      ("/apple-touch-icon.png", "image/png"), ("/brand/icon-192.png", "image/png"),
                      ("/brand/icon-512.png", "image/png"), ("/brand/logo-400.png", "image/png"),
                      ("/brand/mcp-icon.png", "image/png"),
                      ("/brand/tokens.css", "text/css"), ("/brand/lockup-on-light.svg", "image/svg+xml"),
                      ("/brand/lockup-on-dark.svg", "image/svg+xml")):
        get = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev" + url)))
        head = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev" + url, method="HEAD")))
        check("%s serves the expected media type and an empty HEAD" % url,
              get.status == head.status == 200 and get.body and get.headers == head.headers
              and get.headers["content-type"].startswith(mime) and not head.body)

    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/og.png")))
    png = r.body if isinstance(r.body, (bytes, bytearray)) else b""
    ok = png[:8] == b"\x89PNG\r\n\x1a\n"
    size = struct.unpack(">II", png[16:24]) if ok else None
    check("/og.png is a 1200x630 PNG", r.status == 200 and ok and size == (1200, 630),
          "%s %s" % (r.status, size))

    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/llms-full.txt")))
    body = r.body or ""
    check("/llms-full.txt returns 200", r.status == 200, str(r.status))
    check("  and documents every tool the server lists",
          all(t["name"] in body for t in mcp_server.TOOLS), body[:120])
    check("  and links the reference pages", all("https://vetagent.dev%s" % p in body
                                                for p in ("/api", "/unknown", "/method")))


def test_about_identifies_vetagent_in_served_html():
    import json

    worker = entry.Default()
    origin = "https://vetagent.dev"

    def fetch(path):
        return asyncio.run(worker.fetch(FakeRequest(origin + path)))

    response = fetch("/about")
    body = response.body or ""
    check("About serves HTML", response.status == 200
          and "text/html" in (response.headers or {}).get("content-type", ""), str(response.status))
    check("About has one heading and a self-canonical", body.count("<h1>") == 1
          and '<link rel="canonical" href="https://vetagent.dev/about">' in body)
    title = re.findall(r"<title>([^<]+)</title>", body)
    description = re.findall(r'<meta name="description" content="([^"]+)">', body)
    other_pages = "\n".join(fetch(path).body or "" for path in ("/", *(
        path for path in entry.pages.PAGES if path != "/about"
    )))
    check("About has a unique short title and a unique description",
          len(title) == len(description) == 1 and len(title[0]) <= 60
          and title[0] not in other_pages and description[0] not in other_pages)
    structured = re.findall(r'<script type="application/ld\+json">(.*?)</script>', body, re.S)
    organization = json.loads(structured[0]) if len(structured) == 1 else {}
    check("About identifies the Organization and its own site",
          organization.get("@type") == "Organization" and organization.get("name") == "VetAgent"
          and organization.get("url") == origin + "/"
          and organization.get("logo") == "https://vetagent.dev/brand/logo-400.png"
          and "https://github.com/jakegu1/vetagent" in organization.get("sameAs", []))
    check("About explains limitations and provides evidence and feedback links", all(
        part in body.lower() for part in (
            "not financial advice", "not a security audit", "not affiliated", "critical check",
            'href="/method"', "/bench/results.md", "/bench/run_benchmark.py",
            "mailto:hello@vetagent.dev", "github.com/jakegu1/vetagent/issues",
        )))
    check("About requires only HTML", body.count("<script") == len(structured))
    check("About is linked in the reference navigation",
          '<a href="/about">About</a>' in (fetch("/api").body or ""))
    for path in ("/llms.txt", "/llms-full.txt"):
        check("About is linked in " + path, origin + "/about" in (fetch(path).body or ""))
    check("About is listed in the sitemap",
          "<loc>" + origin + "/about</loc>" in (fetch("/sitemap.xml").body or ""))


def test_discovery_guide_and_its_runnable_example():
    import contextlib
    import html
    import json
    from unittest.mock import patch

    def fetch(path):
        return asyncio.run(entry.Default().fetch(FakeRequest("https://vetagent.dev" + path)))

    path = "/tools/find-new-hot-pools"
    url = "https://vetagent.dev" + path
    response = fetch(path)
    body = response.body or ""
    check("discovery guide returns HTML", response.status == 200 and
          "text/html" in response.headers.get("content-type", ""))
    if response.status != 200:
        return
    structured = re.search(r'<script type="application/ld\+json">(.*?)</script>', body, re.S)
    article = json.loads(structured.group(1)) if structured else {}
    check("guide has one heading and an accurate article URL", body.count("<h1>") == 1
          and article.get("@type") == "TechArticle" and article.get("url") == url
          and '<link rel="canonical" href="%s">' % url in body)
    check("API, sitemap and machine-readable reference link to this recipe", all(
        path in fetch(source).body for source in ("/api", "/sitemap.xml", "/llms-full.txt")))
    check("links lead back to integration help and measurement limitations",
          all('href="%s"' % page in body for page in ("/api", "/method")))
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "find_new_hot_pools")
    rows = tool["outputSchema"]["properties"]["pools"]["items"]["properties"]
    expected = set(tool["inputSchema"]["properties"]) | set(tool["outputSchema"]["properties"]) | set(rows)
    fields = re.findall(r"<th scope=\"row\"><code>([^<]+)</code></th>", body)
    check("field tables match only the discovery tool's published contract", set(fields) == expected)
    raw = re.search(r'<pre><code class="language-json">(.*?)</code></pre>', body, re.S)
    check("nested fields and constraints match the actual discovery tool declaration",
          raw is not None and json.loads(html.unescape(raw.group(1))) == {
              key: tool[key] for key in ("name", "inputSchema", "outputSchema")})
    matched = re.search(r'<pre><code class="language-python">(.*?)</code></pre>', body, re.S)
    check("includes a runnable Python example", matched is not None)
    if not matched:
        return
    program = compile(html.unescape(matched.group(1)), "<published discovery example>", "exec")
    handoff = {"address": "So11111111111111111111111111111111111111112", "chain_hint": "solana"}
    client_headers = []

    def run_example(pools, returned_chain="solana", status="ok", tool_error=False, stale=False,
                    assessment_overrides=None):
        calls = []
        def respond(request, **kwargs):
            client_headers.append((request.get_header("User-agent"), request.get_header("X-mcp-client")))
            message = json.loads(request.data)["params"]
            calls.append(message)
            if message["name"] == "find_new_hot_pools":
                data = {"status": status, "count": len(pools), "scanned": 20, "pools": pools}
                if stale:
                    data["served_stale"] = [{"source": "trending", "age_seconds": 300}]
            else:
                data = {"address": handoff["address"], "risk_level": "unknown",
                        "evidence": {"chain_searched": returned_chain}}
                data.update(assessment_overrides or {})
            return io.BytesIO(json.dumps({"result": {"isError": tool_error,
                                                     "structuredContent": data}}).encode())
        output = io.StringIO()
        with patch("urllib.request.urlopen", respond), contextlib.redirect_stdout(output):
            try:
                exec(program, {})
            except RuntimeError as exc:
                output.write(str(exc))
        return calls, output.getvalue().lower()

    row = {"assessment_args": handoff, "pool_id": "not-the-token-address"}
    calls, result = run_example([row])
    check("both published requests identify the example without using the project's self-test tag",
          client_headers == [("PoolDiscoveryExample/1.0", None)] * 2)
    check("public example selects trending before its limit, passes exact handoff and pauses on unknown",
          [x["name"] for x in calls] == ["find_new_hot_pools", "assess_token_risk"]
          and calls[0]["arguments"] == {"chain": "solana", "listing": "trending", "limit": 3}
          and calls[1]["arguments"] == handoff and "unknown" in result and "pause" in result)
    calls, result = run_example([row], returned_chain="base")
    check("example withholds a verdict for a different returned chain",
          len(calls) == 2 and "network" in result and "unknown" not in result)
    for label, overrides in (
        ("same chain and different address", {"address": "11111111111111111111111111111111"}),
        ("contradictory pool scope", {"evidence": {"chain_searched": "solana",
                                                   "best_pair": {"chain": "base"}}}),
        ("contradictory selection", {"network_selection": {"requested_chain": "solana",
                                                            "returned_chain": "base", "status": "different"}}),
    ):
        calls, result = run_example([row], assessment_overrides={"risk_level": "low", **overrides})
        check("public example withholds low for " + label,
              len(calls) == 2 and "low" not in result and bool(result))
    for label, pools, status, error in [("empty", [], "ok", False),
                                        ("no token handoff", [{}], "ok", False),
                                        ("incomplete", [row], "partial", False),
                                        ("tool failed", [row], "ok", True)]:
        calls, result = run_example(pools, status=status, tool_error=error)
        check("example skips assessment when %s" % label, len(calls) == 1 and bool(result))
    calls, result = run_example([row], stale=True)
    check("a stale fallback is visible and cannot be used as a current shortlist",
          len(calls) == 1 and "cached" in result)


def test_an_unissued_verification_token_is_absent_not_wrong():
    """The OpenAI challenge path 404s until a real token exists, and never guesses one.

    Their requirement is that the endpoint return *only* that plugin's token. Serving a
    placeholder, an empty 200, or the string "TODO" would all be a wrong answer where the
    honest answer is no answer -- the same distinction the engine makes between `unknown`
    and `low`, applied to our own plumbing.
    """
    print("\n[pages] the OpenAI challenge answers nothing rather than something wrong")
    w = entry.Default()
    path = "https://vetagent.dev/.well-known/openai-apps-challenge"

    check("no token configured in the repo", entry._OPENAI_CHALLENGE == "",
          repr(entry._OPENAI_CHALLENGE))
    r = asyncio.run(w.fetch(FakeRequest(path)))
    check("unset means 404, not an empty 200", r.status == 404, str(r.status))
    check("and no placeholder body", r.body == "", repr(r.body))

    original = entry._OPENAI_CHALLENGE
    entry._OPENAI_CHALLENGE = "openai-apps-challenge-abc123"
    try:
        r = asyncio.run(w.fetch(FakeRequest(path)))
        check("a set token is served verbatim", r.body == "openai-apps-challenge-abc123",
              repr(r.body))
        check("with nothing wrapped around it",
              r.headers.get("content-type") == "text/plain" and r.status == 200,
              repr(r.headers))
    finally:
        entry._OPENAI_CHALLENGE = original


def test_the_glama_ownership_proof_is_still_served():
    """Glama periodically rechecks the ownership proof at this route.
    A refactor that drops the file would break verification on the next check.

    Why it earned a test on 2026-09-10: punkpeye/awesome-remote-mcp-servers#131 was held by
    an automated triage check reading the Glama connector as unknown/unhealthy. The
    connector turned out to be Healthy, tested 2026-09-10T05:40:19Z, and this route serving
    200 is a precondition of that -- so the question "is our half of it still true" got
    asked, and had no answer in the repo.

    Offline, and deliberately: the realistic regression is a refactor deleting the route,
    not Cloudflare going down. A live fetch would also make CI depend on a third party.
    """
    print(chr(10) + "[pages] the Glama ownership proof is still routed")
    w = entry.Default()
    r = asyncio.run(w.fetch(FakeRequest("https://vetagent.dev/.well-known/glama.json")))
    check("the route answers 200", r.status == 200, str(r.status))
    check("as JSON", (r.headers.get("content-type") or "").startswith("application/json"),
          repr(r.headers.get("content-type")))
    check("carrying a claim token", '"claim"' in r.body and "glama_claim_" in r.body,
          r.body[:80])
    # It is a bare claim and nothing else: Glama parses it, and an extra field or a
    # placeholder would be the same class of wrong answer the OpenAI challenge test above
    # refuses -- something served where nothing is the honest answer.
    import json as _json
    try:
        parsed = _json.loads(r.body)
    except ValueError as e:
        parsed = None
        check("the body is valid JSON", False, str(e))
    if parsed is not None:
        check("the body is valid JSON", True)
        check("it carries exactly $schema and claim",
              set(parsed) == {"$schema", "claim"}, str(sorted(parsed)))
        check("and the claim is not a placeholder",
              parsed.get("claim", "").startswith("glama_claim_")
              and "TODO" not in parsed.get("claim", "")
              and len(parsed.get("claim", "")) > 20, repr(parsed.get("claim"))[:60])


def test_an_unsupported_protocol_version_header_is_refused():
    """Streamable HTTP: "If the server receives a request with an invalid or unsupported
    `MCP-Protocol-Version`, it MUST respond with `400 Bad Request`."

    We answered 200. Measured against production on 2026-09-10: `MCP-Protocol-Version:
    banana` and `1999-01-01` both returned a full `tools/list` result. `SUPPORTED_PROTOCOLS`
    already existed in mcp_server.py and was already the right list -- it negotiated
    `initialize` and was never consulted for the header. The allowlist was there; nothing
    read it.

    Found while checking why an automated triage bot on a directory PR read our Glama
    connector as unhealthy. It was not the cause -- the connector reports Healthy and their
    check POSTs -- but looking for one conformance gap is how you find another.

    Three behaviours, and the third is the one worth being careful about:

    - A known version passes: all three the project already claims.
    - An ABSENT header passes. The spec says the server SHOULD then assume 2025-03-26, and
      refusing would break every client that predates the header. Fail open here, because
      absence is a client that never negotiated, not a client asking for something we
      cannot do.
    - `initialize` is exempt even with a bad header, because a client cannot know the
      negotiated version before it has negotiated. Refusing there would turn a rule about
      subsequent requests into a lockout on the first one.
    """
    print(chr(10) + "[protocol] an unsupported version header is a 400, not a 200")

    listed = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "1"}}}

    def post(body, version=None):
        hdrs = {"user-agent": "probe/1.0"}
        if version is not None:
            hdrs["mcp-protocol-version"] = version

        class Req(FakeRequest):
            async def json(self):
                return body

        original = mcp_server.handle_mcp_request

        async def _handle(msg):
            return {"jsonrpc": "2.0", "id": msg.get("id"), "result": {}}

        mcp_server.handle_mcp_request = _handle
        try:
            w = entry.Default()
            return asyncio.run(w.fetch(Req("https://vetagent.dev/mcp", method="POST",
                                           headers=hdrs)))
        finally:
            mcp_server.handle_mcp_request = original

    for good in mcp_server.SUPPORTED_PROTOCOLS:
        r = post(listed, good)
        check("a supported version passes: %s" % good, r.status == 200, str(r.status))

    r = post(listed, None)
    check("an absent header still passes", r.status == 200, str(r.status))

    for bad in ("banana", "1999-01-01", "2026-13-45", "2025-06-18, 2025-03-26"):
        r = post(listed, bad)
        check("an unsupported version is refused: %r" % bad, r.status == 400, str(r.status))
        check("  and the answer names what we do support: %r" % bad,
              "2025-06-18" in (r.body or ""), (r.body or "")[:100])

    r = post(init, "banana")
    check("initialize stays reachable with a bad header", r.status == 200, str(r.status))


def _call(address="0xdAC17F958D2ee523a2206206994597C13D831ec7", i=1):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call",
            "params": {"name": "assess_token_risk", "arguments": {"address": address}}}


class _Limiter:
    """The Workers rate-limit binding's shape: limit({key}) -> {success}."""

    def __init__(self, allow):
        self.allow, self.keys = allow, []

    async def limit(self, opts):
        key = opts.get("key") if isinstance(opts, dict) else getattr(opts, "key", None)
        self.keys.append(key)
        return {"success": len(self.keys) <= self.allow}


def _post(body, limiter=None, path="/mcp", method="POST", ip="203.0.113.7"):
    """POST through the real fetch(), with the engine stubbed so nothing leaves."""
    engine_calls = []

    class Req(FakeRequest):
        async def json(self):
            return body

    async def _assess(address, *a, **k):
        engine_calls.append(address)
        return {"address": address, "risk_level": "low", "risk_score": 0,
                "confidence": "high", "signals": [], "evidence": {},
                "recommendation": "x"}

    saved = (risk.assess, entry._record)
    risk.assess, entry._record = _assess, (lambda env, blobs, doubles: None)
    try:
        w = entry.Default()
        w.env = types.SimpleNamespace(CALL_LIMITER=limiter) if limiter else None
        hdrs = {"user-agent": "somebodys-bot/1.0", "cf-connecting-ip": ip}
        return asyncio.run(w.fetch(Req("https://vetagent.dev" + path, method=method,
                                       headers=hdrs))), engine_calls
    finally:
        risk.assess, entry._record = saved


def test_the_deploy_flood_cannot_fail_on_a_minute_boundary():
    """W48 / T078 NC1: the minute-boundary argument assumes one caller in one location.
    Within that location,125 calls in less than60 seconds cross at most one boundary
    and force one window past60. It does not hold when fresh connections split by colo.
    The original75-call check could split as30/49 and failed on3 of17 deploys with a
    working counter (2026-09-18 review); one failure inside a minute also needed the
    location dimension. Connection reuse and bounded location aggregates are tested
    separately; only a real429/limited response proves observed enforcement, not a
    precise or worldwide quota. These two assertions retain the count and cf-ray seam.
    """
    print("\n[deploy] count/window bound assumes a single caller and location")
    wf = io.open(os.path.join(ROOT, ".github", "workflows", "deploy.yml"), encoding="utf-8").read()
    step = wf[wf.index("a flooding caller must get 429"):]
    step = step[:step.index("- name:")]
    m = re.search(r"seq 1 (\d+)", step)
    check("the flood sends enough calls that one window must pass the limit",
          bool(m) and int(m.group(1)) >= 125, m.group(0) if m else "no seq")
    check("  and records the data centre each call landed on",
          "cf-ray" in step.lower(), "no cf-ray in the flood step")


def test_one_request_cannot_carry_an_unbounded_batch():
    """Fifty assessments rode in on one POST and were all served.

    Measured by the 2026-09-13 adversarial audit against production: a JSON-RPC batch of
    50 `tools/call` messages returned HTTP 200 and 50 assessments in 1.42 s. Each
    assessment makes about four requests to free upstreams that rate-limit by IP, and a
    Worker's egress IP is shared -- so one such POST spends roughly 200 upstream requests
    of a budget every other caller also draws on, and pushes them into `unknown`. The
    service is free; that makes it the one thing it cannot afford.
    """
    print("\n[abuse] a batch has a ceiling")
    cap = entry.MAX_BATCH
    r, ran = _post([_call(i=i) for i in range(cap + 1)])
    check("a batch over the ceiling is refused", r.status == 400, str(r.status))
    check("  before a single assessment runs", ran == [], "%d ran" % len(ran))
    check("  and the refusal says what the ceiling is", str(cap) in (r.body or ""),
          (r.body or "")[:160])
    r, ran = _post([_call(i=i) for i in range(cap)])
    check("a batch at the ceiling is served", r.status == 200 and len(ran) == cap,
          "%s, %d ran" % (r.status, len(ran)))


def test_a_caller_that_floods_is_slowed_not_served():
    """Nothing limited how fast one caller could spend the shared upstream budget.

    Same audit: ten back-to-back calls, no 429. Calls are counted per minute in the edge
    cache under a hash of the connecting IP. The counter is injected here as
    `env.CALL_LIMITER`; in production it is `_EdgeCounter`, after Cloudflare's own binding
    answered success on 313 calls in 100 s against a limit of 60.

    Fail-open when there is no cache runtime -- local runs -- because
    a limiter that refuses everyone when it breaks turns an abuse control into an outage.
    That choice has a cost, paid in the deploy workflow: the smoke test checks that
    production does answer 429, so "absent" cannot quietly become the permanent state.
    """
    print("\n[abuse] a flooding caller gets 429")
    lim = _Limiter(allow=2)
    for i in range(2):
        r, ran = _post(_call(i=i), limiter=lim)
        check("call %d under the limit is served" % (i + 1), r.status == 200, str(r.status))
    r, ran = _post(_call(i=3), limiter=lim)
    check("the call over the limit is a 429", r.status == 429, str(r.status))
    check("  and runs no assessment", ran == [], str(ran))
    check("  and says when to come back",
          (r.headers or {}).get("retry-after") == str(entry.RATE_LIMIT_PERIOD_SECONDS),
          str(r.headers))
    check("the limiter is keyed by the connecting IP", lim.keys and lim.keys[0] == "203.0.113.7",
          str(lim.keys))

    lim = _Limiter(allow=0)
    r, ran = _post({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                   limiter=lim)
    check("discovery is not rate limited -- it costs no upstream", r.status == 200,
          str(r.status))

    lim = _Limiter(allow=1)
    r, ran = _post([_call(i=1), _call(i=2)], limiter=lim)
    check("each tool call in a batch counts", len(lim.keys) == 2 and len(ran) == 1,
          "keys=%s ran=%d" % (lim.keys, len(ran)))
    check("  and the limited one gets its own error",
          r.status == 200 and "Rate limit" in (r.body or ""), (r.body or "")[:200])

    lim = _Limiter(allow=0)
    r, ran = _post(None, limiter=lim, path="/assess/%s" % ADDRESS, method="GET")
    check("the HTTP interface is limited too", r.status == 429 and ran == [],
          "%s %s" % (r.status, ran))

    r, ran = _post(_call(), limiter=None)
    check("no cache runtime: fail open, served", r.status == 200 and len(ran) == 1,
          str(r.status))


def test_the_worker_hands_its_provider_key_to_the_engine():
    """A key set with `wrangler secret put` has to reach risk.py, or the keyed fallback is
    code that never runs -- the rate limiter's exact shape on its first deploy."""
    print("\n[keys] the Worker's CG_DEMO_KEY secret reaches the engine")

    class Req(FakeRequest):
        async def json(self):
            return {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    saved = risk._onchain_key()
    try:
        w = entry.Default()
        w.env = types.SimpleNamespace(CG_DEMO_KEY="CG-from-a-secret")
        asyncio.run(w.fetch(Req("https://vetagent.dev/mcp", method="POST")))
        check("a request configures the engine with the secret",
              risk._onchain_key() == "CG-from-a-secret", str(risk._onchain_key() is not None))
        w.env = types.SimpleNamespace()
        asyncio.run(w.fetch(Req("https://vetagent.dev/mcp", method="POST")))
        check("no secret: the engine is keyless again", risk._onchain_key() is None,
              "a key survived its secret being removed")
    finally:
        risk.configure(types.SimpleNamespace(CG_DEMO_KEY=saved) if saved else None)


def test_traded_depth_gap_records_a_fixed_unique_label():
    """T-012 AC 5a: telemetry names the actual new gap without copying upstream text."""
    print("\n[T-012] a traded depth gap has its own fixed telemetry class")
    pair = {"chainId": "bsc", "dexId": "pancakeswap",
            "baseToken": {"address": ADDRESS, "symbol": "TKN"},
            "quoteToken": {"address": "0xq"},
            "txns": {"h24": {"buys": 10540, "sells": 148}}}
    original = risk._fetch_json

    async def stub(url, *a, **kw):
        if "dex/tokens" in url:
            return {"pairs": [pair]}
        if "dex/search" in url:
            return {"pairs": []}
        if "geckoterminal" in url:
            return {"data": []}
        return risk.NO_DATA if "honeypot.is" in url or "rugcheck" in url else None

    risk._fetch_json = stub
    try:
        observed = asyncio.run(risk.assess(ADDRESS, chain_hint="bsc"))
        gaps = (observed.get("evidence") or {}).get("data_gaps") or []
        answer = {"risk_level": "unknown", "unknown_kind": "coverage", "evidence": {"data_gaps": gaps}}
        why = entry._why_unknown(answer)
        match = re.fullmatch(r"coverage\|liquidity:([a-z ]+)\|sellability:no record", why)
        label = match.group(1) if match else ""
        prior_labels = {word for phrase, word in entry._GAP_CLASSES
                        if phrase not in next((g["reason"] for g in gaps
                                              if g.get("dimension") == "liquidity"), "")}
        check("T-012 telemetry records exactly the fixed new class and no-record class",
              bool(match) and label not in prior_labels and label not in ("other", "no depth"), why)
        check("T-012 telemetry label contains only lowercase words", bool(re.fullmatch(r"[a-z ]+", label)), label)
        check("T-012 telemetry does not copy the address or trade count",
              ADDRESS.lower() not in why.lower() and not re.search(r"\d", why), why)
        pair["txns"] = {"h24": {"buys": 0, "sells": 0}}
        untraded = asyncio.run(risk.assess(ADDRESS, chain_hint="bsc"))
        old = {"risk_level": "unknown", "unknown_kind": "coverage", "evidence": untraded["evidence"]}
        check("T-012 untraded depth gap retains its existing telemetry label",
              entry._why_unknown(old) == "coverage|liquidity:no depth|sellability:no record",
              entry._why_unknown(old))
    finally:
        risk._fetch_json = original


def test_unknown_page_distinguishes_traded_depth_from_absence():
    """T-012 AC 6b: the public absence paragraph states the narrow unknown case."""
    import pages
    print("\n[T-012] /unknown names the traded-depth exception")
    section = pages.UNKNOWN_HTML.split("<h2>When the absence is the answer</h2>", 1)[-1].split("<h2>", 1)[0]
    check("T-012 /unknown says traded pools are not an absence", "not an absence" in section, section)
    check("T-012 /unknown names last-day sells, missing depth and unknown",
          all(x in section for x in ("sells", "last day", "depth", "unknown")), section)
    check("T-012 /unknown adds no digits to the rule", not re.search(r"\d", section), section)
    check("T-012 /unknown promises no rating for retry", "retry" not in section.lower(), section)


def _t012_transaction_container_cases():
    cases = []
    for level in ("txns", "h24"):
        for label, value in (("list", [1]), ("text", "bad"), ("integer", 1),
                             ("true", True), ("false", False), ("null", None),
                             ("empty", {})):
            fields = {"txns": value if level == "txns" else {"h24": value}}
            cases.append((level + " " + label, fields, False))
    return cases + [("txns missing", {}, False), ("h24 missing", {"txns": {}}, False),
                    ("finite positive sells", {"txns": {"h24": {"buys": 0, "sells": 3}}}, True)]


def test_malformed_trade_containers_preserve_http_and_mcp_assessments():
    """T-012 fix (b): real routes keep their complete verdict on unavailable containers."""
    import json
    print("\n[T-012] malformed transactions preserve the HTTP and MCP seams")
    token_url = "https://api.dexscreener.com/latest/dex/tokens/" + ADDRESS.lower()
    simulator_url = ("https://api.honeypot.is/v2/IsHoneypot?address="
                     + ADDRESS.lower() + "&chainID=56")
    saved = risk._fetch_json, entry._record, dict(risk._ONCHAIN)
    try:
        for label, fields, traded in _t012_transaction_container_cases():
            pair = {"chainId": "bsc", "dexId": "uniswap",
                    "baseToken": {"address": ADDRESS, "symbol": "TKN"},
                    "quoteToken": {"address": "0xq"}, **fields}
            for route in ("http", "mcp"):
                calls, recorded = [], []

                async def fetch(url, *a, **kw):
                    calls.append((url, bool(kw.get("mark_missing"))))
                    if url == token_url:
                        return {"pairs": [pair]}
                    if url == simulator_url:
                        return risk.NO_DATA
                    raise AssertionError("Unmatched local fixture URL: " + url)

                risk._fetch_json = fetch
                entry._record = lambda env, blobs, doubles: recorded.append(blobs)
                body = ({"address": ADDRESS, "chain_hint": "bsc"} if route == "http" else
                        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": "assess_token_risk",
                                    "arguments": {"address": ADDRESS, "chain_hint": "bsc"}}})

                class Request(FakeRequest):
                    async def json(self):
                        return body

                    async def text(self):
                        return json.dumps(body)

                prefix = "T-012 %s container %s: " % (route, label)
                response, payload, error = None, {}, ""
                try:
                    response = asyncio.run(entry.Default().fetch(Request(
                        "https://offline.invalid/" + ("assess" if route == "http" else "mcp"),
                        method="POST", headers={"content-type": "application/json",
                                                "x-mcp-client": "vetagent-offline-acceptance"})))
                    payload = json.loads(response.body)
                except Exception as exc:
                    error = type(exc).__name__
                check(prefix + "transport completes without raising", not error, error)
                check(prefix + "HTTP succeeds", response is not None and response.status == 200,
                      str(response.status if response is not None else None))
                check(prefix + "only the same two fixture requests",
                      calls == [(token_url, False), (simulator_url, True)], str(calls))
                result = payload.get("result") or {} if route == "mcp" else payload
                answer = result.get("structuredContent") or {} if route == "mcp" else result
                check(prefix + "no protocol or tool error", "error" not in payload and not result.get("isError"),
                      str(payload))
                check(prefix + "no unsafe exception detail",
                      "detail" not in payload and not any(word in str(payload) for word in
                                                         ("AttributeError", "has no attribute", "Traceback")),
                      str(payload))
                expected = "unknown" if traded else "high"
                check(prefix + "complete structured verdict",
                      answer.get("risk_level") == expected and isinstance(answer.get("signals"), list)
                      and isinstance(answer.get("evidence"), dict), str(answer))
                check(prefix + "score and driver are unchanged",
                      answer.get("risk_score") == (40 if traded else 70)
                      and (answer.get("driver") or {}).get("category") == ("sellability" if traded else "no_liquidity"),
                      str(answer))
                escalation = any(s.get("name") == "Nothing about this token can be verified"
                                 for s in answer.get("signals", []))
                check(prefix + "only the valid sell avoids no-trace", escalation is not traded, str(escalation))
                gaps = (answer.get("evidence") or {}).get("data_gaps") or []
                depth = next((g for g in gaps if g.get("dimension") == "liquidity"), {})
                simulator = next((g for g in gaps if g.get("dimension") == "sellability"), {})
                check(prefix + "critical depth gap has no invented sell evidence",
                      "liquidity" in risk._CRITICAL_DIMENSIONS and depth.get("reason") == (
                          risk._TRADED_DEPTH_REASON if traded else "about the token: no source reported pool depth"),
                      str(depth))
                check(prefix + "critical simulator gap stays",
                      "sellability" in risk._CRITICAL_DIMENSIONS and simulator.get("reason") ==
                      "about the token: the sell simulator has no record of this token", str(simulator))
                check(prefix + "valid traded control abstains and high keeps its action",
                      answer.get("next_action") == ("abstain" if traded else None), str(answer.get("next_action")))
                check(prefix + "telemetry carries the verdict without identifying the token",
                      len(recorded) == 1 and recorded[0][2] == expected
                      and ADDRESS.lower() not in str(recorded).lower(), str(recorded))
                if route == "mcp":
                    content = result.get("content") or []
                    text_answer = {}
                    try:
                        text_answer = json.loads(content[0]["text"])
                    except (IndexError, KeyError, TypeError, ValueError):
                        pass
                    check(prefix + "MCP text equals its structured assessment",
                          bool(answer) and text_answer == answer and payload.get("id") == 1, str(content))
    finally:
        risk._fetch_json, entry._record = saved[:2]
        risk._ONCHAIN.clear()
        risk._ONCHAIN.update(saved[2])


def _evidence_fixture(name):
    import json
    with open(os.path.join(ROOT, "tests", "fixtures", name), encoding="utf-8") as source:
        return json.load(source)


async def _evidence_endpoint(surface, tool, address, chain, routes, *, verbose=True, extra=None, rpc=None):
    """Drive the actual Worker endpoint with only the supplied upstream responses."""
    import json
    import socket
    import subprocess
    from datetime import datetime, timezone
    from unittest.mock import patch

    calls = []

    def deny(*args, **kwargs):
        raise AssertionError("unexpected I/O in evidence test")

    async def fetch(url, **kwargs):
        if rpc is not None and kwargs.get("method") == "POST":
            return await rpc(url, **kwargs)
        label, status, body = routes[url]
        calls.append(label)
        if status is None:
            raise TimeoutError

        async def content():
            return json.dumps(body, allow_nan=False)

        return types.SimpleNamespace(status=status, text=content)

    async def no_owner(*args, **kwargs):
        return None

    async def no_cache(*args, **kwargs):
        return None, None

    class MCPRequest(FakeRequest):
        async def json(self):
            return {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": tool, "arguments": {
                        "address": address, "chain_hint": chain, **({"verbose": True} if verbose else {}),
                        **(extra or {})}}}

    if surface == "MCP":
        request = MCPRequest("https://offline.invalid/mcp", method="POST")
    elif surface == "POST":
        class PostRequest(FakeRequest):
            async def text(self):
                return json.dumps({"address": address, "chain_hint": chain, "verbose": verbose,
                                   **(extra or {})})
        request = PostRequest("https://offline.invalid/assess", method="POST")
    else:
        from urllib.parse import urlencode
        path = "assess" if tool == "assess_token_risk" else "liquidity"
        query = {"chain": chain, **({"verbose": "true"} if verbose else {}), **(extra or {})}
        request = FakeRequest("https://offline.invalid/%s/%s?%s" % (path, address, urlencode(query)))
    pin = risk._BENCH_NOW.set(datetime(2026, 11, 10, tzinfo=timezone.utc))
    try:
        with patch.object(socket.socket, "connect", deny), patch.object(socket, "getaddrinfo", deny), \
                patch.object(subprocess, "Popen", deny), patch.object(risk, "cf_fetch", fetch), \
                patch.object(risk, "_cache_get", no_cache), patch.object(risk, "_cache_put", no_cache), \
                patch.object(risk, "_owner_powers", no_owner), patch.object(entry, "_record"), \
                patch.dict(risk._ONCHAIN, {"key": "", "unusable": False}):
            response = await entry.Default().fetch(request)
    finally:
        risk._BENCH_NOW.reset(pin)
    result = json.loads(response.body)
    if surface == "MCP":
        result = (result.get("result") or {}).get("structuredContent") or {}
    return result, calls, response.status


_T115_TOKEN = "0x" + "12" * 20
_T115_POOL = "0x" + "34" * 20
_T115_QUOTE = "0x4200000000000000000000000000000000000006"
_T115_ZERO = "0x" + "0" * 40
_T115_DEAD = "0x" + "0" * 36 + "dead"
_T115_BLOCK = "0x106"
_T115_HASH = "0x" + "ab" * 32
_T115_SUPPLY = 10**40


async def _t115_liquidity(surface, variant="complete", *, opt=True, chain="base"):
    import json
    rpc_calls = []
    pool = "0x" + "34" * 32 if variant == "v4" else _T115_POOL
    market = {
        "pairAddress": pool, "chainId": "base", "dexId": "uniswap", "priceUsd": "1",
        "liquidity": {"usd": 80000}, "baseToken": {"address": _T115_TOKEN},
        "quoteToken": {"address": _T115_QUOTE},
    }
    markets = [market]
    if variant == "conflicting market":
        markets.append(dict(market, quoteToken={"address": "0x" + "ef" * 20}))
    if variant == "drained":
        market["liquidity"] = {"usd": 0}
    if variant == "no market":
        markets = []
    if variant == "unsupported":
        market["chainId"] = "polygon"

    def word(value):
        return "0x%064x" % (int(value, 16) if isinstance(value, str) else value)

    async def rpc(url, **kwargs):
        if kwargs.get("redirect") not in ("follow", "manual", None):
            raise TypeError("workerd requires redirect follow or manual")
        payload = json.loads(kwargs["body"])
        method, params = payload["method"], payload["params"]
        rpc_calls.append((url, method, params))
        assert kwargs.get("redirect") == "manual"
        reply = {"jsonrpc": "2.0", "id": payload["id"]}
        if method == "eth_chainId":
            reply["result"] = "0x1" if variant == "wrong chain" else "0x2105"
            if variant == "wrong envelope":
                reply["id"] = True
            if variant == "JSON code 429":
                reply["error"] = {"code": 429}
        elif method == "eth_getBlockByNumber":
            reply["result"] = {"number": _T115_BLOCK, "hash": _T115_HASH}
            if params[0] != "latest" and variant == "reorg":
                reply["result"]["hash"] = "0x" + "bc" * 32
            if params[0] != "latest" and variant == "missing final block":
                reply["result"] = None
        elif method == "eth_call":
            target, data = params[0]["to"], params[0]["data"]
            if target == _T115_POOL:
                assert data in {"0x0dfe1681", "0xd21220a7"}
                result = word(_T115_QUOTE if data == "0x0dfe1681" else _T115_TOKEN)
                if data == "0x0dfe1681" and variant == "wrong pool":
                    result = word("0x" + "41" * 20)
                if data == "0x0dfe1681" and variant == "bad pool padding":
                    result = "0x01" + result[4:]
            else:
                assert target == _T115_TOKEN
                balances = {_T115_POOL: _T115_SUPPLY // 4, _T115_ZERO: 0, _T115_DEAD: 1}
                if variant == "excess":
                    balances[_T115_DEAD] = _T115_SUPPLY
                if data == "0x18160ddd":
                    result = word(0 if variant == "zero supply" else _T115_SUPPLY)
                    if variant == "bad supply ABI":
                        result = "0x01"
                else:
                    assert data.startswith("0x70a08231") and len(data) == 74
                    holder = "0x" + data[-40:]
                    result = "0x01" if holder == _T115_DEAD and variant == "bad balance ABI" else word(balances[holder])
                    if holder == _T115_DEAD and variant == "rpc error and result":
                        reply["error"] = {"code": -32000, "message": "mock failure"}
            reply["result"] = result
        else:
            raise AssertionError(method)

        async def content():
            return json.dumps(reply)

        if method == "eth_chainId" and variant == "redirected RPC":
            async def unread():
                rpc_calls.append((url, "read redirect body", []))
                raise AssertionError("do not parse a redirect body")
            return types.SimpleNamespace(status=307, text=unread)
        if method == "eth_chainId" and variant in {"chain rate limited", "chain unavailable"}:
            return types.SimpleNamespace(status=429 if variant == "chain rate limited" else 503, text=content)
        if method == "eth_getBlockByNumber" and variant == "block rate limited":
            return types.SimpleNamespace(status=429, text=content)
        return types.SimpleNamespace(status=200, text=content)

    extra = {}
    if surface == "MCP" and opt is not None:
        extra = {"include_known_address_balances": opt, "comparison_context": []}
    elif surface == "REST" and opt is not None:
        extra = {"include_known_address_balances": str(opt).lower()}
    result, calls, http = await _evidence_endpoint(surface, "get_token_liquidity", _T115_TOKEN, chain, {
        "https://api.dexscreener.com/latest/dex/tokens/" + _T115_TOKEN: ("market", 200, {"pairs": markets}),
        "https://api.dexscreener.com/token-pairs/v1/bsc/" + _T115_TOKEN: ("preferred", 200, []),
        "https://api.geckoterminal.com/api/v2/networks/base/tokens/" + _T115_TOKEN + "/pools":
            ("fallback", 200, {"data": []}),
    }, extra=extra, rpc=rpc)
    return result, calls, rpc_calls, http


def test_t115_known_address_balances_are_opt_in_exact_and_same_block():
    async def run():
        for surface in ("MCP", "REST"):
            base, old, no_rpc, http = await _t115_liquidity(surface, opt=False)
            answer, calls, rpc, new_http = await _t115_liquidity(surface)
            reading = answer.pop("known_address_balances", {})
            base.pop("checked_at", None)
            answer.pop("checked_at", None)
            for body in (base, answer):
                for row in body.get("comparison_context", []):
                    row.pop("checked_at", None)
            check("T115 %s opt-in leaves liquidity, observation history and market reads intact" % surface,
                  http == new_http == 200 and base == answer and not no_rpc and old == calls == ["market"],
                  str((answer, calls)))
            check("T115 %s nine RPC operations use the existing Base node and pin every contract read" % surface,
                  len(rpc) == 9 and {x[0] for x in rpc} == {"https://mainnet.base.org"}
                  and rpc[0][1:] == ("eth_chainId", [])
                  and rpc[1][1:] == ("eth_getBlockByNumber", ["latest", False])
                  and rpc[-1][1:] == ("eth_getBlockByNumber", [_T115_BLOCK, False])
                  and all(m == "eth_call" and args[1] == _T115_BLOCK for _, m, args in rpc[2:-1]), str(rpc))
            samples = reading.get("balances", {})
            check("T115 %s verifies scope, raw integers, zero and a tiny positive share" % surface,
                  reading.get("status") == "ok" and reading.get("address") == _T115_TOKEN
                  and reading.get("chain") == "base" and reading.get("pool_id") == _T115_POOL
                  and reading.get("block_number") == "262" and reading.get("block_hash") == _T115_HASH
                  and reading.get("source") == "public_rpc" and reading.get("total_supply_raw") == str(_T115_SUPPLY)
                  and [(samples.get(k, {}).get("address"), samples.get(k, {}).get("balance_raw"),
                        samples.get(k, {}).get("supply_percent")) for k in ("pool", "zero", "dead")]
                  == [(_T115_POOL, str(_T115_SUPPLY // 4), "25.000000"), (_T115_ZERO, "0", "0.000000"),
                      (_T115_DEAD, "1", "<0.000001")], str(reading))
        omitted, _, rpc, _ = await _t115_liquidity("REST", opt=None)
        check("T115 legacy lookup makes no optional reads", not rpc and "known_address_balances" not in omitted)

    asyncio.run(run())


def test_t115_wrong_scope_and_partial_or_invalid_rpc_never_become_zero():
    async def run():
        for variant, chain, reason, limit in (
            ("complete", "bsc", "network_mismatch", 0),
            ("unsupported", "polygon", "unsupported_network", 0),
            ("no market", "base", "network_unconfirmed", 0),
            ("wrong chain", "base", "rpc_chain_mismatch", 1),
            ("wrong envelope", "base", "rpc_chain_unavailable", 1),
            ("redirected RPC", "base", "rpc_chain_unavailable", 1),
            ("zero supply", "base", "invalid_total_supply", 9),
            ("bad supply ABI", "base", "invalid_total_supply", 9),
            ("reorg", "base", "block_changed", 9),
            ("missing final block", "base", "block_unconfirmed", 9),
            ("excess", "base", "balances_exceed_supply", 9),
        ):
            result, _, rpc, http = await _t115_liquidity("MCP", variant, chain=chain)
            reading = result.get("known_address_balances", {})
            check("T115 %s leaves a tagged unavailable observation and usable liquidity" % reason,
                  http == 200 and reading.get("status") == "unavailable" and reading.get("reason") == reason
                  and not reading.get("balances") and len(rpc) <= limit
                  and (variant == "no market" or result.get("liquidity_usd") == 80000), str((reading, rpc)))
            if variant == "redirected RPC":
                check("T115 refuses the provider redirect after one request to the approved node",
                      rpc == [("https://mainnet.base.org", "eth_chainId", [])], str(rpc))
        for variant, role, reason, count in (
            ("v4", "pool", "pool_id_not_address", 6),
            ("conflicting market", "pool", "pool_identity_unconfirmed", 6),
            ("wrong pool", "pool", "pool_tokens_mismatch", 8),
            ("bad pool padding", "pool", "pool_tokens_unavailable", 8),
            ("bad balance ABI", "dead", "balance_unavailable", 9),
            ("rpc error and result", "dead", "balance_unavailable", 9),
        ):
            result, _, rpc, _ = await _t115_liquidity("MCP", variant)
            reading = result.get("known_address_balances", {})
            balances = reading.get("balances", {})
            missing = balances.get(role, {})
            check("T115 %s retains only verified partial observations" % variant,
                  len(rpc) == count and reading.get("status") == "partial" and reading.get("block_hash") == _T115_HASH
                  and missing.get("status") == "unavailable" and missing.get("reason") == reason
                  and "balance_raw" not in missing and balances.get("zero", {}).get("balance_raw") == "0",
                  str((reading, rpc)))
        result, _, rpc, _ = await _t115_liquidity("MCP", "drained")
        check("T115 an identified drained market can still have a measured token balance",
              result.get("status") == "drained" and result.get("liquidity_usd") == 0
              and result.get("known_address_balances", {}).get("status") == "ok" and len(rpc) == 9,
              str(result))

    asyncio.run(run())


def test_t115_first_chain_rpc_rate_limit_is_explicit_and_does_not_retry():
    async def run():
        for surface in ("MCP", "REST"):
            for variant, reason, count in (
                ("chain rate limited", "rpc_rate_limited", 1),
                ("chain unavailable", "rpc_chain_unavailable", 1),
                ("JSON code 429", "rpc_chain_unavailable", 1),
                ("block rate limited", "block_unavailable", 2),
            ):
                result, calls, rpc, http_status = await _t115_liquidity(surface, variant)
                reading = result.get("known_address_balances", {})
                message = reading.get("message", "").lower()
                check("T115 %s reports %s without retrying or losing market liquidity" % (surface, variant),
                      http_status == 200 and result.get("status") == "ok" and result.get("liquidity_usd") == 80000
                      and result.get("best_pair_address") == _T115_POOL and calls == ["market"]
                      and reading.get("status") == "unavailable" and reading.get("reason") == reason
                      and "balances" not in reading and [m for _, m, _ in rpc] ==
                      (["eth_chainId"] if count == 1 else ["eth_chainId", "eth_getBlockByNumber"])
                      and (("rate limit" in message and "manually" in message) if reason == "rpc_rate_limited"
                           else not message), str((reading, rpc)))

    asyncio.run(run())


async def _t114_assessment(surface, status, *, verbose=True, variant="regular"):
    address, pool = "0x" + "ab" * 20, "0x" + "cd" * 20
    market = {"chainId": "base", "dexId": "uniswap", "pairAddress": pool,
              "baseToken": {"address": address, "symbol": "T114"},
              "quoteToken": {"address": "0x4200000000000000000000000000000000000006"},
              "liquidity": {"usd": 1000}, "priceUsd": "0.01",
              "pairCreatedAt": 1793577600000,  # Eight days before the frozen assessment clock.
              "volume": {"h24": 5}, "txns": {"h24": {"buys": 2, "sells": 1}}}
    peers = []
    if variant == "independent high":
        peers = [dict(market, pairAddress="0x" + "de" * 20,
                      baseToken={"address": "0x" + "ef" * 20, "symbol": "T114"},
                      liquidity={"usd": 2_000_000})]
    if variant == "observed sells":
        market.update(liquidity={"usd": 80_000}, txns={"h24": {"buys": 120, "sells": 53}})
    simulation = {"token": {"address": address}, "chain": {"id": 8453}, "pairAddress": pool,
                  "simulationSuccess": True, "honeypotResult": {"isHoneypot": False},
                  "simulationResult": {"buyTax": 0, "sellTax": 0, "transferTax": 0},
                  "summary": {"risk": "low", "riskLevel": 1}}
    if variant == "failed trade":
        simulation.update(simulationSuccess=False, simulationError="SELL_FAILED")
        del simulation["simulationResult"]
    if variant == "tax and holder":
        simulation["simulationResult"]["sellTax"] = 26
        simulation["holderAnalysis"] = {"holders": 100, "failed": 5}
        simulation["contractCode"] = {"openSource": False}
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=8453"
    return await _evidence_endpoint(surface, "assess_token_risk", address, "base", {
        "https://api.dexscreener.com/latest/dex/tokens/" + address: ("market", 200, {"pairs": [market]}),
        "https://api.dexscreener.com/latest/dex/search?q=T114": ("ticker", 200, {"pairs": peers}),
        sell: ("simulator", status, simulation if status == 200 else {}),
        sell + "&pair=" + pool: ("retry", 404, {}),
    }, verbose=verbose)


def test_t133_report_only_the_observed_simulator_lookup():
    answer, calls, status = asyncio.run(_t114_assessment("MCP", 404))
    warnings = [s for s in answer["signals"] if s["category"] == "sellability"]
    check("T133 simulator 404 preserves the observed gap and market driver",
          status == 200 and calls == ["market", "ticker", "simulator"]
          and (answer["risk_level"], answer["risk_score"], answer["driver"]["category"]) == ("high", 78, "liquidity")
          and "next_action" not in answer and answer["evidence"]["data_gaps"] == [{
              "dimension": "sellability", "source": "honeypot.is",
              "reason": "about the token: the sell simulator has no record of this token"}])
    check("T133 a single simulator's missing record says nothing about every simulator or market legitimacy",
          len(warnings) == 1 and warnings[0]["severity"] == "warn"
          and warnings[0]["name"] == "No simulation record from Honeypot.is"
          and warnings[0]["message"] == "Honeypot.is returned no simulation record for this lookup. "
          "Sellability remains unverified.")
    failure, failed_calls, failed_status = asyncio.run(_t114_assessment("MCP", 429))
    check("T133 a rate limit remains retryable and distinct from no record",
          failed_status == 200 and calls == failed_calls and failure["risk_level"] == "unknown"
          and failure["unknown_kind"] == "infrastructure" and failure["next_action"] == "retry"
          and failure["retry_after_seconds"] > 0
          and entry._why_unknown(failure) == "infrastructure|sellability:honeypot.is 429")


def test_t114_simulator_outage_is_a_visible_gap_without_risk_corroboration():
    from unittest.mock import patch

    async def no_wait(*args, **kwargs):
        pass

    async def run():
        for surface, verbose in (("MCP", False), ("MCP", True), ("REST", False)):
            healthy, usual_calls, healthy_status = await _t114_assessment(surface, 200, verbose=verbose)
            expected_market = [s for s in healthy.get("signals", [])
                               if s["category"] in {"liquidity", "freshness", "lifecycle"}]
            check("T114 %s verbose=%s successful provider result keeps medium/68" % (surface, verbose),
                  healthy_status == 200 and (healthy.get("risk_level"), healthy.get("risk_score")) == ("medium", 68)
                  and len(expected_market) == 3
                  and all(s["severity"] in ("warn", "critical") for s in expected_market)
                  and usual_calls == ["market", "ticker", "simulator"], str((healthy, usual_calls)))
            for failure, detail, attempts in ((429, "429", 1), (503, "503", 3), (None, "TimeoutError", 3)):
                result, calls, http_status = await _t114_assessment(surface, failure, verbose=verbose)
                signals = result.get("signals", [])
                gap = {"dimension": "sellability", "source": "honeypot.is",
                       "reason": "upstream request failed (honeypot.is %s)" % detail}
                check("T114 %s verbose=%s %s is unknown/68 and keeps the market driver" % (surface, verbose, detail),
                      http_status == 200 and (result.get("risk_level"), result.get("risk_score")) == ("unknown", 68)
                      and result.get("next_action") == "retry" and result.get("driver") == healthy.get("driver")
                      and result.get("evidence", {}).get("best_pair") == healthy.get("evidence", {}).get("best_pair")
                      and result.get("evidence", {}).get("data_gaps") == [gap]
                      and all(s in signals for s in expected_market)
                      and calls == usual_calls[:2] + ["simulator"] * attempts, str((result, calls)))
                check("T114 %s verbose=%s %s coverage warning remains visible" % (surface, verbose, detail),
                      any(s["name"] == "Sellability unverified" and s["severity"] == "info"
                          and s["category"] == "coverage" and "request" in s["message"] for s in signals),
                      str(signals))

        for variant, status, expected in (
            ("regular", 404, ("high", 78, "sellability", "No simulation record from Honeypot.is")),
            ("failed trade", 200, ("high", 78, "sellability", "Sellability unverified")),
            ("tax and holder", 200, ("high", None, "sell_tax", "Extreme transaction tax")),
            ("independent high", 429, ("high", 84, "impersonation", "Almost certainly not the token you meant")),
            ("observed sells", 429, ("unknown", None, "sellability", "Sells are completing on-chain for other holders")),
        ):
            answer, calls, _ = await _t114_assessment("MCP", status, variant=variant)
            level, score, category, name = expected
            check("T114 %s keeps its original attribution" % variant,
                  answer.get("risk_level") == level and (score is None or answer.get("risk_score") == score)
                  and any(s["category"] == category and s["name"] == name for s in answer.get("signals", [])),
                  str((answer, calls)))
            if variant == "independent high":
                check("T114 high market risk exposes actual provider failure in its visible warning",
                      answer.get("driver", {}).get("category") == category
                      and any(s["category"] == "coverage" and "honeypot.is 429" in s["message"]
                              for s in answer.get("signals", []))
                      and answer.get("evidence", {}).get("data_gaps", [])[0]["reason"]
                      == "upstream request failed (honeypot.is 429)", str(answer))
            elif variant == "tax and holder":
                provider = answer.get("evidence", {}).get("honeypot", {})
                check("T114 holder sell failures and contract evidence remain visible beside sell tax",
                      provider.get("holder_analysis", {}).get("failed") == 5
                      and "5 of 100 sampled holders" in answer.get("recommendation", "")
                      and any(s["name"] == "Contract is closed source" for s in answer.get("signals", [])),
                      str(answer))
            elif variant == "observed sells":
                check("T114 observed trades remain separate from the missing simulation",
                      answer.get("evidence", {}).get("sellability_from_chain", {}).get("sells_24h") == 53
                      and answer.get("evidence", {}).get("data_gaps", [])[0]["reason"]
                      == "upstream request failed (honeypot.is 429)", str(answer))
            elif variant in {"regular", "failed trade"}:
                reason = answer.get("evidence", {}).get("data_gaps", [])[0]["reason"]
                check("T114 actual provider response preserves token-side sell gap",
                      reason.startswith("about the token:") and
                      ("no record" if variant == "regular" else "SELL_FAILED") in reason, reason)

    with patch.object(risk.asyncio, "sleep", no_wait):
        asyncio.run(run())


def test_rejected_simulator_subject_requires_identity_review():
    # A requested token can itself be the pool the simulator chose. The two
    # assets it actually traded then exclude the requested token.
    address, pool, quote = _T115_TOKEN, _T115_POOL, _T115_QUOTE
    other = "0x" + "ab" * 20
    market = {"chainId": "base", "pairAddress": pool, "priceUsd": "1",
              "baseToken": {"address": address}, "quoteToken": {"address": quote},
              "liquidity": {"usd": 95000}, "txns": {"h24": {"buys": 10, "sells": 3}}}
    pair = {"address": address, "token0": quote, "token1": other}
    foreign = {"pair": {"chainId": "8453", "pair": pair}, "pairAddress": address,
               "simulationSuccess": True, "honeypotResult": {"isHoneypot": False},
               "simulationResult": {"buyTax": 0, "sellTax": 0}}
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=8453"
    mismatch = "response identifies another token or chain"

    async def call(body, surface="MCP", verbose=True, extra=None, *, listing=market, market_status=200, sell_status=200):
        routes = {
            "https://api.dexscreener.com/latest/dex/tokens/" + address:
                ("market", market_status, {"pairs": [listing]}),
            "https://api.geckoterminal.com/api/v2/networks/base/tokens/" + address + "/pools":
                ("fallback", market_status, {"data": []}),
            sell: ("sell", sell_status, body),
            sell + "&pair=" + pool: ("retry", 404, {}),
        }
        return await _evidence_endpoint(surface, "assess_token_risk", address, "base", routes,
                                        verbose=verbose, extra=extra)

    async def run():
        for surface in ("REST", "POST", "MCP"):
            for verbose in (False, True):
                for extra in ({}, {"require_requested_network": True},
                              {"require_requested_network": True, "reference_pool_id": pool}):
                    result, calls, status = await call(foreign, surface, verbose, extra)
                    ev = result["evidence"]
                    tag = "%s verbose=%s options=%d" % (surface, verbose, len(extra))
                    warnings = [s for s in result["signals"] if s["severity"] == "warn"]
                    check(tag + " keeps the original refusal and a single warning",
                          status == 200 and calls == ["market", "sell"] and result["risk_level"] == "unknown"
                          and result["risk_score"] == 30 and result["confidence"] == "low"
                          and len(warnings) == 1 and warnings[0]["category"] == "sellability"
                          and "honeypot" not in ev and "max_sell" not in ev and ev["pool_link"] == "unknown"
                          and not any(s["name"] == "Buys and sells normally" for s in result["signals"]))
                    if "reference_pool_id" in extra:
                        ref = ev["reference_pool"]
                        check(tag + " keeps the market but withholds simulator attribution",
                              ref["assessment_market"]["relation"] == "same"
                              and ref["simulator"] == {"relation": "unknown", "pool_id": None})
                    advice = result["recommendation"].lower()
                    check(tag + " calls for identity review without a timed retry",
                          result["unknown_kind"] == "coverage" and result["next_action"] == "abstain"
                          and "retry_after_seconds" not in result and ev.get("sell_evidence_conflict") is True
                          and "token address and network" in advice and "manual review" in advice
                          and "retry in about a minute" not in advice
                          and entry._why_unknown(result) == "coverage|sellability:evidence conflict")

        for label, fields, confirmed in (
            ("different token", {"token": {"address": other}}, True),
            ("different network", {"chain": {"id": "1"}}, True),
            ("different pair network", {"pair": {"chainId": 56}, "chain": None}, True),
            ("missing token structure", dict(foreign, token=None), True),
            ("invalid chain structure", dict(foreign, chain=[]), True),
            ("invalid pair structure", {"pair": None, "token": {"address": other}}, True),
            ("matching token but contrary sides", dict(foreign, token={"address": address}), True),
            ("missing declaration", {"token": {"address": None}}, False),
            ("malformed address", {"token": {"address": other + "\n"}}, False),
            ("unreadable network", {"chain": {"id": "bad"}}, False),
            ("boolean network", {"chain": {"id": True}}, False),
            ("same numeric network", {"chain": {"id": "08453"}}, False),
            ("duplicate sides", {"pair": {"pair": dict(pair, token0="0x" + "AB" * 20)}}, False),
            ("malformed side", {"pair": {"pair": dict(pair, token1=other + "\n")}}, False),
            ("incomplete sides", {"pair": {"pair": {"token0": other, "token1": None}}}, False),
        ):
            result, calls, status = await call(fields)
            ev = result["evidence"]
            check(label + " distinguishes contradiction from invalid data",
                  status == 200 and calls == ["market", "sell"] and result["risk_level"] == "unknown"
                  and result["next_action"] == ("abstain" if confirmed else "retry")
                  and ev.get("sell_evidence_conflict") is (True if confirmed else None)
                  and (mismatch in ev["data_gaps"][0]["reason"]) == confirmed
                  and any(mismatch in s["message"] for s in result["signals"]) == confirmed)

        for label, body in (
            ("adverse", dict(foreign, honeypotResult={"isHoneypot": True},
                             holderAnalysis={"holders": 100, "failed": 100})),
            ("failed", dict(foreign, simulationSuccess=False, simulationError="BUY_FAILED")),
        ):
            result, calls, _ = await call(body)
            check(label + " foreign claims cannot rate the token or trigger a pool recheck",
                  result["risk_level"] == "unknown" and result["risk_score"] == 30 and calls == ["market", "sell"]
                  and result["next_action"] == "abstain" and "honeypot" not in result["evidence"])

        same_token = dict(foreign, pair={"chainId": 8453, "pair": dict(pair, token1=address)})
        result, calls, _ = await call(same_token)
        check("a different pool for the same token keeps its original result",
              result["risk_level"] == "low" and result["risk_score"] == 0 and calls == ["market", "sell"]
              and result["evidence"]["pool_link"] == "different" and "sell_evidence_conflict" not in result["evidence"])
        partial, _, _ = await call({"pair": {"pair": {"token0": other}}})
        check("one side alone does not prove a subject conflict",
              "sell_evidence_conflict" not in partial["evidence"] and partial["risk_level"] == "unknown")

        thin = dict(market, liquidity={"usd": 1000}, pairCreatedAt=1793577600000,
                    volume={"h24": 5}, txns={"h24": {"buys": 2, "sells": 1}})
        high, calls, _ = await call(foreign, listing=thin)
        check("independent market risk remains high despite the rejected simulation",
              high["risk_level"] == "high" and high["risk_score"] == 78 and high["confidence"] == "low"
              and not {"unknown_kind", "next_action", "retry_after_seconds"}.intersection(high)
              and high["recommendation"].startswith("High risk") and calls == ["market", "sell"])
        check("high also calls for manual identity review after its own risk advice",
              high["evidence"].get("sell_evidence_conflict") is True and "manual review" in high["recommendation"]
              and "token address and network" in high["recommendation"].lower())
        outage, calls, _ = await call(foreign, sell_status=None)
        check("a timeout retains its own retry and cannot prove a different subject",
              outage["unknown_kind"] == "infrastructure" and outage["next_action"] == "retry"
              and outage["retry_after_seconds"] == 60 and "sell_evidence_conflict" not in outage["evidence"]
              and calls == ["market"] + ["sell"] * 3)
        mixed, calls, _ = await call(foreign, market_status=503)
        check("a separate market outage still merits its own timed retry",
              mixed["risk_level"] == "unknown" and mixed["risk_score"] == 40 and mixed["unknown_kind"] == "mixed"
              and mixed["next_action"] == "retry" and mixed["retry_after_seconds"] == 60
              and mixed["evidence"].get("sell_evidence_conflict") is True
              and "temporary failure" in mixed["recommendation"] and "manual review" in mixed["recommendation"]
              and calls == ["market"] * 3 + ["fallback"] * 3 + ["sell"])

    asyncio.run(run())


async def _subject_refresh_case(body, *, cached=(), failed=(), age=75, code=429, thin=False):
    """Use real refresh, fallback and request state with offline transport and storage."""
    import json
    import socket
    from datetime import datetime, timezone
    from unittest.mock import patch

    address = _T115_TOKEN
    market = dict(chainId="base", pairAddress=_T115_POOL, priceUsd="1",
                  baseToken=dict(address=address), quoteToken=dict(address=_T115_QUOTE),
                  liquidity=dict(usd=95000), txns=dict(h24=dict(buys=10, sells=3)))
    if thin:
        market.update(liquidity=dict(usd=1000), pairCreatedAt=1793577600000,
                      volume=dict(h24=5), txns=dict(h24=dict(buys=2, sells=1)))
    if "search" in cached:
        market["baseToken"]["symbol"] = "EXAMPLE"
    dex = "https://api.dexscreener.com/latest/dex/"
    routes = {
        dex + "tokens/" + address: ("market", {"pairs": [market]}),
        dex + "search?q=EXAMPLE": ("search", {"pairs": []}),
        "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=8453": ("sell", body),
    }
    calls = []

    def deny(*args, **kwargs):
        raise AssertionError("unexpected I/O in refresh test")

    async def cache(url):
        name, data = routes[url]
        return (data, age) if name in cached else (None, None)

    async def fetch(url, **kwargs):
        name, data = routes[url]
        calls.append(name)
        status = code if name in failed else 200
        if status is None:
            raise TimeoutError

        async def content():
            return json.dumps(data if status == 200 else {})

        return types.SimpleNamespace(status=status, text=content)

    async def noop(*args, **kwargs):
        pass

    request = FakeRequest("https://offline.invalid/assess/" + address + "?chain=base")
    pin = risk._BENCH_NOW.set(datetime(2026, 11, 10, tzinfo=timezone.utc))
    try:
        with patch.object(socket.socket, "connect", deny), patch.object(socket, "getaddrinfo", deny), \
                patch.object(subprocess, "Popen", deny), patch.object(risk, "cf_fetch", fetch), \
                patch.object(risk, "_cache_get", cache), patch.object(risk, "_cache_put", noop), \
                patch.object(risk, "_owner_powers", noop), patch.object(entry, "_record"), \
                patch.object(asyncio, "sleep", noop), patch.dict(risk._ONCHAIN, {"key": "", "unusable": False}):
            response = await entry.Default().fetch(request)
    finally:
        risk._BENCH_NOW.reset(pin)
    assert response.status == 200
    return json.loads(response.body), calls


def test_subject_conflict_keeps_failed_refresh():
    wrong = dict(simulationSuccess=True, simulationResult=dict(buyTax=0, sellTax=0),
                 honeypotResult=dict(isHoneypot=False),
                 pair=dict(chainId=8453, pair=dict(address=_T115_TOKEN, token0=_T115_QUOTE, token1="0x" + "ab" * 20)))
    sources = {"market": ("liquidity", "dexscreener"), "sell": ("sellability", "honeypot.is")}
    hosts = {"market": "api.dexscreener.com", "sell": "api.honeypot.is"}

    async def run():
        for name, code, age in (("sell", 429, 75), ("market", 503, 75),
                                ("sell", None, 60.1), ("market", 429, 900)):
            result, calls = await _subject_refresh_case(wrong, cached=[name], failed=[name], age=age, code=code)
            ev = result["evidence"]
            tag = "F1 refresh %s %s age=%s " % (name, code, age)
            expected = [key for key in ("market", "sell") for _ in range(3 if key == name and code != 429 else 1)]
            warnings = [s["category"] for s in result["signals"] if s["severity"] == "warn"]
            check(tag + "preserves scoring and disclosure",
                  calls == expected and result["risk_level"] == "unknown" and result["risk_score"] == 30
                  and result["confidence"] == "low" and warnings == ["sellability"]
                  and result["evidence_max_age_seconds"] == (61 if age == 60.1 else age)
                  and ev["served_stale"] == [{"source": hosts[name], "age_seconds": int(age)}])
            advice = result["recommendation"].lower()
            gaps = ev["data_gaps"]
            failures = [g for g in gaps if g["reason"].startswith("upstream request failed")]
            check(tag + "separates outage and manual review",
                  result["unknown_kind"] == "mixed" and result["next_action"] == "retry"
                  and result.get("retry_after_seconds") == 60 and ev.get("sell_evidence_conflict") is True
                  and "manual review" in advice and "token address and network" in advice
                  and "only for the temporary failure" in advice and "do not retry" not in advice
                  and len(gaps) == 2 and len(failures) == 1
                  and (failures[0]["dimension"], failures[0]["source"]) == sources[name]
                  and "https" not in str(gaps) and _T115_TOKEN not in str(gaps)
                  and any(g["reason"].startswith("sell evidence conflict:") for g in gaps))

        both, calls = await _subject_refresh_case(wrong, cached=sources, failed=sources)
        gaps = both["evidence"]["data_gaps"]
        check("F1 refresh two failures still merit just one retry",
              calls == ["market", "sell"] and both["risk_score"] == 30 and both["unknown_kind"] == "mixed"
              and both["next_action"] == "retry" and both.get("retry_after_seconds") == 60
              and "manual review" in both["recommendation"] and len(gaps) == 3
              and {(g["dimension"], g["source"]) for g in gaps if g["reason"].startswith("upstream request failed")}
              == set(sources.values()))

        for name, age, failed, expected in (
            ("market", 60, ["market"], ["sell"]), ("sell", 60, ["sell"], ["market"]),
            ("search", 75, ["search"], ["market", "search", "sell"]),
            ("sell", 75, [], ["market", "sell"]), ("", 0, [], ["market", "sell"]),
        ):
            result, calls = await _subject_refresh_case(wrong, cached=[name], failed=failed, age=age)
            ev = result["evidence"]
            check("F1 refresh %s age=%d no critical outage" % (name or "isolated", age),
                  calls == expected and result["unknown_kind"] == "coverage" and result["next_action"] == "abstain"
                  and "retry_after_seconds" not in result and "manual review" in result["recommendation"]
                  and ("served_stale" in ev) == (name == "search") and len(ev["data_gaps"]) == 1
                  and ev.get("sell_evidence_conflict") is True)

        outage, calls = await _subject_refresh_case(wrong, cached=["sell"], failed=["sell"], age=901)
        check("F1 refresh expired cache cannot prove a conflict",
              calls == ["market", "sell"] and outage["unknown_kind"] == "infrastructure"
              and outage["next_action"] == "retry" and outage.get("retry_after_seconds") == 60
              and not {"served_stale", "sell_evidence_conflict"}.intersection(outage["evidence"]))
        high, calls = await _subject_refresh_case(wrong, cached=["sell"], failed=["sell"], thin=True)
        check("F1 refresh independent high keeps its advice",
              calls == ["market", "sell"] and high["risk_level"] == "high" and high["risk_score"] == 78
              and high["confidence"] == "low" and high["recommendation"].startswith("High risk")
              and "manual review" in high["recommendation"] and "served_stale" in high["evidence"]
              and len(high["evidence"]["data_gaps"]) == 1
              and not {"unknown_kind", "next_action", "retry_after_seconds"}.intersection(high))

    asyncio.run(run())


def test_subject_conflict_rejects_oversized_chain():
    clean = dict(simulationSuccess=True, simulationResult=dict(buyTax=0, sellTax=0),
                 honeypotResult=dict(isHoneypot=False))
    other = "0x" + "ab" * 20
    limit = 10**20
    mismatch = "response identifies another token or chain"

    async def run():
        for convert in (int, str):
            large = convert(limit)
            network = {"id": large}
            for name, fields, confirmed in (
                ("network", dict(chain=network), False),
                ("pair", dict(pair=dict(chainId=large)), False),
                ("both", dict(chain=network, pair=dict(chainId=large)), False),
                ("last valid", dict(chain=dict(id=convert(limit - 1))), True),
                ("independent chain", dict(chain=network, pair=dict(chainId=1)), True),
                ("independent token", dict(chain=network, token=dict(address=other)), True),
                ("independent sides", dict(chain=network, pair=dict(pair=dict(token0=_T115_QUOTE, token1=other))), True),
            ):
                body = dict(clean, **fields)
                result, calls = await _subject_refresh_case(body)
                ev = result["evidence"]
                tag = "F1 chain %s %s " % (convert.__name__, name)
                check(tag + "preserves the original refusal",
                      calls == ["market", "sell"] and result["risk_level"] == "unknown"
                      and result["risk_score"] == 30 and result["confidence"] == "low"
                      and "honeypot" not in ev and ev["pool_link"] == "unknown"
                      and risk._sell_evidence_issue(body, _T115_TOKEN, "base") == mismatch)
                check(tag + "requires a valid contradiction",
                      result["unknown_kind"] == ("coverage" if confirmed else "infrastructure")
                      and result["next_action"] == ("abstain" if confirmed else "retry")
                      and result.get("retry_after_seconds") == (None if confirmed else 60)
                      and ev.get("sell_evidence_conflict") is (True if confirmed else None)
                      and ("manual review" in result["recommendation"]) == confirmed
                      and (mismatch in ev["data_gaps"][0]["reason"]) == confirmed)
            identity = risk._reported_simulator_identity(dict(chain=network))
            check("F1 chain %s preserves pool correlation inputs" % convert.__name__,
                  identity["invalid_response"] is (convert is str)
                  and identity["chain_ids"] == ({large} if convert is int else set()))

    asyncio.run(run())


async def _empty_market_case(surface, cached, *, age=75, chain="base", nullable=False,
                             listed=False, missing=False, verbose=False):
    """Exercise the actual stale-on-error path with an empty primary listing."""
    import json
    import socket
    from unittest.mock import patch

    address, pool = _T115_TOKEN, _T115_POOL
    fallback = dict(id="base_" + pool, attributes=dict(address=pool, base_token_price_usd="1",
                    reserve_in_usd="95000", transactions=dict(h24=dict(buys=10, sells=3))),
                    relationships=dict(base_token=dict(data=dict(id="base_" + address)),
                                       quote_token=dict(data=dict(id="base_" + _T115_QUOTE))))
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + ("&chainID=8453" if chain else "")
    routes = {
        "https://api.dexscreener.com/latest/dex/tokens/" + address: ("dex", {"pairs": None if nullable else []}),
        sell: ("sell", {"token": {"address": "0x" + "ab" * 20}, "simulationSuccess": True}),
    }
    for net in ("eth", "base", "bsc", "polygon_pos"):
        url = "https://api.geckoterminal.com/api/v2/networks/%s/tokens/%s/pools" % (net, address)
        routes[url] = net, {"data": [fallback] if listed and net == "base" else []}
    args = dict(address=address, verbose=verbose)
    if chain:
        args["chain_hint"] = chain
    calls = []

    class Request(FakeRequest):
        async def text(self):
            return json.dumps(args)

        async def json(self):
            return dict(jsonrpc="2.0", id=1, method="tools/call",
                        params=dict(name="assess_token_risk", arguments=args))

    def deny(*args, **kwargs):
        raise AssertionError("unexpected I/O in empty market test")

    async def cache(url):
        label, body = routes[url]
        return (body, age) if label in cached else (None, None)

    async def fetch(url, **kwargs):
        label, body = routes[url]
        calls.append(label)
        status = 404 if missing and label == "base" else 429 if label in cached else 200

        async def content():
            return json.dumps(body if status == 200 else {})

        return types.SimpleNamespace(status=status, text=content)

    async def noop(*args, **kwargs):
        pass

    origin = "https://offline.invalid"
    request = (Request(origin + "/assess/" + address + "?chain=base&verbose=" + str(verbose).lower())
               if surface == "GET" else Request(origin + ("/mcp" if surface == "MCP" else "/assess"), "POST"))
    with patch.object(socket.socket, "connect", deny), patch.object(socket, "getaddrinfo", deny), \
            patch.object(subprocess, "Popen", deny), patch.object(risk, "cf_fetch", fetch), \
            patch.object(risk, "_cache_get", cache), patch.object(risk, "_cache_put", noop), \
            patch.object(risk, "_owner_powers", noop), patch.object(entry, "_record"), \
            patch.object(asyncio, "sleep", noop), patch.dict(risk._ONCHAIN, {"key": "", "unusable": False}):
        response = await entry.Default().fetch(request)
    result = json.loads(response.body)
    if surface == "MCP":
        result = result["result"]["structuredContent"]
    return result, calls, response.status


def test_subject_conflict_keeps_stale_empty_market_retry():
    """An empty listing can depend on a failed refresh even though it has no rows."""
    dex, gt = ("liquidity", "dexscreener"), ("liquidity", "geckoterminal")
    sell = "sellability", "honeypot.is"
    usual = ["dex", "base", "sell"]

    async def run():
        for surface, cached, failures, options in (
            ("GET", ("dex",), [dex], {}),
            ("POST", ("base",), [gt], {"verbose": True}),
            ("MCP", ("dex", "base"), [dex, gt], {"age": 900}),
            ("MCP", ("dex",), [dex], {"nullable": True, "missing": True}),
            ("GET", ("base", "sell"), [gt, sell], {"verbose": True}),
            ("POST", ("eth", "bsc"), [gt], {"chain": None}),
        ):
            result, calls, status = await _empty_market_case(surface, cached, **options)
            ev = result["evidence"]
            tag = "F1 empty %s %s " % (surface, ",".join(cached))
            expected = usual if "chain" not in options else ["dex", "eth", "base", "bsc", "polygon_pos", "sell"]
            check(tag + "preserves status, scoring, warnings and request budget",
                  status == 200 and calls == expected and result["risk_level"] == "unknown"
                  and result["risk_score"] == 40 and result["confidence"] == "low"
                  and [s["category"] for s in result["signals"] if s["severity"] == "warn"]
                  == ["no_liquidity", "sellability"] and "honeypot" not in ev
                  and len(ev.get("served_stale", ())) == len(cached)
                  and result["evidence_max_age_seconds"] == options.get("age", 75))
            gaps = ev["data_gaps"]
            reported = [(g["dimension"], g["source"]) for g in gaps
                        if g["reason"].startswith("upstream request failed: refresh failed")]
            check(tag + "reports each failed refresh once alongside the conflict",
                  sorted(reported) == sorted(failures) and len(gaps) == len(failures) + 1
                  and any(g["reason"].startswith("sell evidence conflict:") for g in gaps)
                  and ev.get("sell_evidence_conflict") is True and "https" not in str(gaps)
                  and _T115_TOKEN not in str(gaps))
            advice = result["recommendation"].lower()
            check(tag + "retries only the temporary failure and withholds present absence",
                  result["unknown_kind"] == "mixed" and result["next_action"] == "retry"
                  and result.get("retry_after_seconds") == 60 and "manual review" in advice
                  and "token address and network" in advice and "only for the temporary failure" in advice
                  and "automated actions paused" in advice and "do not retry" not in advice
                  and "no source can see this token" not in advice and "that is about the token" not in advice
                  and "seconds old" in advice)

        for label, cached, options, expected in (
            ("live", (), {}, usual),
            ("fresh cache", ("dex", "base"), {"age": 60}, ["sell"]),
            ("fallback 404", ("base",), {"missing": True}, usual),
            ("fresh listing", ("dex",), {"listed": True}, usual),
        ):
            result, calls, status = await _empty_market_case("GET", cached, **options)
            ev = result["evidence"]
            listed = bool(options.get("listed"))
            check("F1 empty " + label + " adds no retry",
                  status == 200 and calls == expected and result["risk_level"] == "unknown"
                  and result["risk_score"] == (30 if listed else 40) and result["unknown_kind"] == "coverage"
                  and result["next_action"] == "abstain" and "retry_after_seconds" not in result
                  and ev.get("sell_evidence_conflict") is True and "manual review" in result["recommendation"]
                  and ("served_stale" in ev) == listed and len(ev["data_gaps"]) == (1 if listed else 2)
                  and ev.get("liquidity_source") == ("geckoterminal" if listed else None))

        expired, calls, status = await _empty_market_case("MCP", ("base",), age=901)
        gaps = expired["evidence"]["data_gaps"]
        check("F1 empty expired fallback remains an unanswered lookup",
              status == 200 and calls == usual and expired["unknown_kind"] == "mixed"
              and expired["next_action"] == "retry" and expired.get("retry_after_seconds") == 60
              and "served_stale" not in expired["evidence"] and len(gaps) == 2
              and gaps[0]["source"] == "dexscreener+geckoterminal" and "did not answer" in gaps[0]["reason"])

    asyncio.run(run())


def test_holder_sell_conflict_stops_retries_on_every_assessment_route():
    from test_mcp import _a2_module, _a2_envelope

    address = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
    pool = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    market = next(p for p in _evidence_fixture("ds_weth.json")["pairs"]
                  if p["pairAddress"].lower() == pool)
    market = dict(market, traders={"h24": {"sellers": 500}})
    simulator = {"token": {"address": address}, "chain": {"id": 1}, "pairAddress": pool,
                 "simulationSuccess": True, "honeypotResult": {"isHoneypot": False},
                 "simulationResult": {"buyTax": 0, "sellTax": 0, "transferTax": 0},
                 "summary": {"risk": "low", "riskLevel": 1},
                 "holderAnalysis": {"holders": 100, "failed": 0, "siphoned": 1}}
    routes = {"https://api.dexscreener.com/latest/dex/tokens/" + address: ("market", 200, {"pairs": [market]}),
              "https://api.dexscreener.com/latest/dex/search?q=WETH": ("ticker", 200, {"pairs": []}),
              "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=1": ("sell", 200, simulator)}
    policy = _a2_module()
    published_schema = next(tool["outputSchema"] for tool in mcp_server.TOOLS
                            if tool["name"] == "assess_token_risk")
    properties = published_schema["properties"]
    legacy_kinds = ["infrastructure", "coverage", "mixed"]
    check("published unknown_kind keeps the closed legacy enum",
          properties["unknown_kind"]["enum"] == legacy_kinds)
    evidence_schema = properties["evidence"]
    check("conflicting sell evidence adds only an optional boolean marker",
          evidence_schema["properties"].get("sell_evidence_conflict", {}).get("type") == "boolean"
          and "sell_evidence_conflict" not in evidence_schema.get("required", []))

    async def run():
        for surface in ("REST", "POST", "MCP"):
            for verbose in (False, True):
                result, calls, status = await _evidence_endpoint(
                    surface, "assess_token_risk", address, "ethereum", routes, verbose=verbose)
                check("holder conflict remains an unknown with its original warning and one simulator call",
                      status == 200 and result.get("risk_level") == "unknown" and calls.count("sell") == 1
                      and any(s["name"] == "Sellability unverified" and
                              "holder sell evidence" in s["message"] for s in result.get("signals", [])))
                check("holder conflict calls for manual review with no retry delay",
                      result.get("unknown_kind") == "coverage" and result.get("next_action") == "abstain"
                      and result["evidence"].get("sell_evidence_conflict") is True
                      and "retry_after_seconds" not in result and "manual review" in result["recommendation"]
                      and "retry in about a minute" not in result["recommendation"])
                gaps = result["evidence"]["data_gaps"]
                check("holder conflict reason remains identifiable without recording raw data",
                      any(g["reason"] == "sell evidence conflict: simulation conflicts with holder sell evidence"
                          for g in gaps) and entry._why_unknown(result) == "coverage|sellability:evidence conflict")
                action = (policy.route_mcp(_a2_envelope(result)) if surface == "MCP"
                          else policy.route_http(result))
                check("existing client reads the legacy coverage action and abstains",
                      action == {"action": "abstain", "reason": "coverage_requires_abstention",
                                 "retry_after_seconds": None})


        sell_url = next(url for url, (label, _, _) in routes.items() if label == "sell")
        holder = "simulation conflicts with holder sell evidence"
        summary = "simulation conflicts with the upstream risk summary"
        error = "simulation success conflicts with a reported error"
        cases = (
            ("summary and holders", dict(simulator, summary={"risk": "honeypot", "riskLevel": 100}),
             (summary, holder)),
            ("error and holders", dict(simulator, simulationError="SELL_FAILED"), (error, holder)),
            ("all three", dict(simulator, simulationError="SELL_FAILED",
                               summary={"risk": "honeypot", "riskLevel": 100}), (error, summary, holder)),
            ("summary only", {key: value for key, value in
                              dict(simulator, summary={"risk": "honeypot", "riskLevel": 100}).items()
                              if key != "holderAnalysis"}, (summary,)),
            ("error only", {key: value for key, value in
                            dict(simulator, simulationError="SELL_FAILED").items()
                            if key != "holderAnalysis"}, (error,)),
        )
        reference, baseline_calls, _ = await _evidence_endpoint(
            "MCP", "assess_token_risk", address, "ethereum", routes)
        reference_signals = [(s["name"], s["severity"], s["category"]) for s in reference["signals"]]
        for surface in ("REST", "POST", "MCP"):
            for label, candidate, issues in cases:
                custom = dict(routes, **{sell_url: ("sell", 200, candidate)})
                result, calls, status = await _evidence_endpoint(
                    surface, "assess_token_risk", address, "ethereum", custom)
                gaps = result["evidence"].get("data_gaps", [])
                reasons = [g["reason"] for g in gaps if g["dimension"] == "sellability"]
                warnings = [s for s in result["signals"] if s["name"] == "Sellability unverified"]
                tag = "%s %s" % (surface, label)
                check(tag + " retains each contradiction in one conflict gap and one warn",
                      len(reasons) == len(warnings) == 1 and reasons[0].startswith("sell evidence conflict: ")
                      and all(issue in reasons[0] and issue in warnings[0]["message"] for issue in issues))
                check(tag + " preserves verdict, score, signal strengths and ordered requests",
                      status == 200 and result["risk_level"] == reference["risk_level"] == "unknown"
                      and result["risk_score"] == reference["risk_score"] and calls == baseline_calls
                      and [(s["name"], s["severity"], s["category"]) for s in result["signals"]] == reference_signals)
                check(tag + " uses legacy abstention and retains the original simulator error",
                      result.get("unknown_kind") == "coverage" and result.get("next_action") == "abstain"
                      and result["evidence"].get("sell_evidence_conflict") is True
                      and "retry_after_seconds" not in result
                      and result["evidence"]["honeypot"]["simulation_error"] == candidate.get("simulationError"))

    asyncio.run(run())


def test_t086_sell_evidence_at_both_entry_points():
    print("\n[T086] explicit simulation evidence is required on both attempts")
    address = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
    pool = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
    clean = {"token": {"address": address}, "chain": {"id": 1}, "pairAddress": pool,
             "pair": {"chainId": 1, "pair": {"address": pool}},
             "simulationSuccess": True, "honeypotResult": {"isHoneypot": False},
             "simulationResult": {"buyTax": 0, "sellTax": 0, "transferTax": 0},
             "summary": {"risk": "low", "riskLevel": 1}}
    failed = {"simulationSuccess": False, "simulationError": "BUY_FAILED"}
    market = next(p for p in _evidence_fixture("ds_weth.json")["pairs"]
                  if p["pairAddress"].lower() == pool)
    ds = "https://api.dexscreener.com/latest/dex/tokens/" + address
    search = "https://api.dexscreener.com/latest/dex/search?q=WETH"
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=1"
    retry_url = sell + "&pair=" + market["pairAddress"]
    gt = "https://api.geckoterminal.com/api/v2/networks/eth/tokens/" + address + "/pools"
    malformed = {
        "wrong token": dict(clean, token={"address": "0x" + "a" * 40}),
        "wrong chain": dict(clean, chain={"id": 56}),
        "wrong pair chain": dict(clean, pair={"chainId": 56}),
        "null identity": dict(clean, token=None),
        "wrong venue tokens": dict(clean, pair={"chainId": 1, "pair": {
            "token0": "0x" + "a" * 40, "token1": "0x" + "b" * 40}}),
        "no simulation result": dict(clean, simulationResult=None),
        "bad tax": dict(clean, simulationResult={"buyTax": 0, "sellTax": "n/a"}),
        "missing success": {k: v for k, v in clean.items() if k != "simulationSuccess"},
        "success with error": dict(clean, simulationError="SELL_FAILED"),
        "siphoned holders": dict(clean, holderAnalysis={"holders": 100, "failed": 0, "siphoned": 1}),
        "all holders fail": dict(clean, holderAnalysis={"holders": 10, "failed": 10}),
        "partial holder evidence": dict(clean, holderAnalysis={"siphoned": 1}),
        "empty holder evidence": dict(clean, holderAnalysis={}),
        "siphoning flag": dict(clean, summary={"risk": "low", "riskLevel": 1,
                                                "flags": [{"flag": "medium_siphon_rate"}]}),
        "malformed result container": dict(clean, simulationResult=[0]),
    }
    market = dict(market, traders={"h24": {"sellers": 500}})
    async def call(surface, initial, retry, fallback=False, *, verbose=True):
        routes = {ds: ("market", 200, {"pairs": [] if fallback else [market]}),
                  gt: ("fallback", 200, _evidence_fixture("gt_weth_anchor_pools.json")),
                  search: ("ticker", 200, {"pairs": []}),
                  sell: ("sell", 200, initial), retry_url: ("retry", 200, retry),
                  sell + "&pair=0x7380e4a66f89e9fd4db32e6c6e9934130123ae66": ("retry", 200, retry)}
        return await _evidence_endpoint(surface, "assess_token_risk", address, "ethereum", routes, verbose=verbose)

    async def run():
        for surface in ("MCP", "REST"):
            for label, candidate in malformed.items():
                for phase in ("initial", "retry"):
                    initial, retry = (candidate, clean) if phase == "initial" else (failed, candidate)
                    result, calls, status = await call(surface, initial, retry)
                    ev = result.get("evidence") or {}
                    messages = [s["name"] for s in result.get("signals", [])]
                    check("T086 %s %s %s fails closed" % (surface, phase, label),
                          status == 200 and result.get("risk_level") == "unknown"
                          and any(g["dimension"] == "sellability" for g in ev.get("data_gaps", []))
                          and "Buys and sells normally" not in messages
                          and "Simulation completed" not in messages
                          and calls.count("retry") == (1 if phase == "retry" else 0))
            wrong_pool = dict(clean, pairAddress="0x" + "c" * 40)
            result, calls, _ = await call(surface, failed, wrong_pool)
            check("T086 %s wrong retry venue cannot replace failure" % surface,
                  result.get("risk_level") == "unknown" and calls[-1] == "retry"
                  and any("BUY_FAILED" in g["reason"] for g in result.get("evidence", {}).get("data_gaps", [])))
            recheck = dict(malformed["siphoned holders"], summary={"risk": "honeypot", "riskLevel": 100},
                           simulationError="SELL_FAILED")
            for verbose in (False, True):
                base, base_calls, _ = await call(surface, failed, wrong_pool, verbose=verbose)
                resumed, calls, status = await call(surface, failed, recheck, verbose=verbose)
                ev = resumed["evidence"]
                note = [g["reason"] for g in ev["data_gaps"] if "on the requested-pool recheck" in g["reason"]]
                check("T086 %s verified recheck keeps all contradictions as unadopted evidence" % surface,
                      status == 200 and len(note) == 1 and note[0].startswith("sell evidence conflict: ")
                      and all(part in note[0] for part in ("reported error", "upstream risk summary",
                                                          "holder sell evidence", "not adopted"))
                      and ev.get("sell_evidence_conflict") is True and resumed.get("next_action") == "abstain")
                check("T086 %s conflict on recheck retains the first failure, signals, score and reads" % surface,
                      resumed["signals"] == base["signals"] and calls == base_calls
                      and all(resumed[key] == base[key] for key in ("risk_level", "risk_score", "confidence"))
                      and ev["honeypot"] == base["evidence"]["honeypot"]
                      and ev["honeypot"]["simulation_error"] == "BUY_FAILED"
                      and base["evidence"]["data_gaps"] == [
                          gap for gap in ev["data_gaps"] if "on the requested-pool recheck" not in gap["reason"]]
                      and (not verbose or ev["pool_link_details"]["retry"]["accepted"] is False))
            for label, invalid in (
                ("wrong token", dict(recheck, token={"address": "0x" + "a" * 40})),
                ("missing token", dict(recheck, token={})),
                ("wrong chain", dict(recheck, chain={"id": 56})),
                ("missing chain", dict(recheck, chain={}, pair={"pair": {"address": pool}})),
                ("wrong pool", dict(recheck, pairAddress="0x" + "c" * 40)),
                ("missing pool", {k: v for k, v in dict(recheck, pair={"chainId": 1}).items()
                                  if k != "pairAddress"}),
                ("wrong second side", dict(recheck, pair={"chainId": 1, "pair": {
                    "address": pool, "token0": address, "token1": "0x" + "a" * 40}})),
                ("unreadable simulation", dict(recheck, simulationResult={"buyTax": 0})),
            ):
                rejected, calls, _ = await call(surface, failed, invalid, verbose=False)
                ev = rejected["evidence"]
                check("T086 %s %s cannot attribute a recheck conflict" % (surface, label),
                      ev.get("sell_evidence_conflict") is None and calls.count("retry") == 1
                      and any("BUY_FAILED" in g["reason"] for g in ev["data_gaps"])
                      and not any("on the requested-pool recheck" in g["reason"] for g in ev["data_gaps"]))
            result, calls, _ = await call(surface, failed, clean)
            check("T086 %s matching retry supplies observed sell" % surface,
                  result.get("risk_level") == "low" and calls[-1] == "retry")
            result, _, _ = await call(surface, malformed["wrong token"], clean, fallback=True)
            check("T086 %s fallback also records a sellability gap" % surface,
                  result.get("risk_level") == "unknown"
                  and result.get("evidence", {}).get("liquidity_reserve_check") == "not_checkable")
            holder_result, _, _ = await call(surface, malformed["siphoned holders"], clean)
            check("T086 %s conflicting holder observations remain visible" % surface,
                  holder_result.get("evidence", {}).get("honeypot", {}).get("holder_analysis", {})
                  .get("siphoned") == 1)
            contested = dict(clean, honeypotResult={"isHoneypot": True},
                             summary={"risk": "honeypot", "riskLevel": 100},
                             holderAnalysis={"holders": 1555, "failed": 1})
            for label, broken in (("missing taxes", dict(contested, simulationResult=None)),
                                  ("reported failure", dict(contested, simulationError="SELL_FAILED"))):
                first, _, _ = await call(surface, broken, clean)
                second, _, _ = await call(surface, failed, broken)
                check("T086 %s incomplete flagged evidence cannot release or replace (%s)" % (surface, label),
                      first.get("risk_level") != "low" and second.get("risk_level") == "unknown"
                      and any("BUY_FAILED" in g["reason"] for g in second.get("evidence", {}).get("data_gaps", [])))
            complete, _, _ = await call(surface, failed, contested)
            check("T086 %s complete matching evidence still allows a contested release" % surface,
                  complete.get("risk_level") == "low")
            adverse = dict(contested, summary={"flags": "malformed"},
                           holderAnalysis={"holders": 100, "failed": 60})
            result, _, _ = await call(surface, adverse, clean)
            check("T086 %s invalid optional metadata preserves the matching fatal holder evidence" % surface,
                  result.get("risk_level") == "high"
                  and result.get("evidence", {}).get("honeypot", {}).get("holder_analysis", {}).get("failed") == 60)

    asyncio.run(run())


def test_t087_market_evidence_at_both_entry_points():
    print("\n[T087] a market response must belong to the requested token")
    import copy

    address = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
    market = next(p for p in _evidence_fixture("ds_weth.json")["pairs"]
                  if p["pairAddress"].lower() == "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640")
    unrelated = copy.deepcopy(market)
    for token in ("baseToken", "quoteToken"):
        unrelated[token]["address"] = "0x" + "f" * 40
    unrelated["liquidity"]["usd"] = 10**11
    rows = _evidence_fixture("gt_weth_anchor_pools.json")["data"]
    foreign = copy.deepcopy(rows[0])
    foreign["id"] = foreign["id"].replace("eth_", "bsc_")
    for side in ("base_token", "quote_token"):
        data = foreign["relationships"][side]["data"]
        data["id"] = data["id"].replace("eth_", "bsc_")
    no_relationships = dict(rows[0], relationships={})
    composite_namespace = copy.deepcopy(rows[0])
    for side in ("base_token", "quote_token"):
        data = composite_namespace["relationships"][side]["data"]
        data["id"] = data["id"].replace("eth_", "eth_bsc_")
    invalid_ticker = copy.deepcopy(market)
    invalid_ticker["baseToken"]["symbol"] = "WETH\ud800"
    ds = "https://api.dexscreener.com/latest/dex/tokens/" + address
    gt = "https://api.geckoterminal.com/api/v2/networks/eth/tokens/" + address + "/pools"
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=1"
    search = "https://api.dexscreener.com/latest/dex/search?q=WETH"
    clean = {"simulationSuccess": True, "honeypotResult": {"isHoneypot": False},
             "simulationResult": {"buyTax": 0, "sellTax": 0, "transferTax": 0},
             "summary": {"risk": "low", "riskLevel": 1}}
    async def run():
        for surface in ("MCP", "REST"):
            for label, primary, fallback, market_status, risk_level, sell_status in (
                ("genuine empty", {"pairs": None}, {"data": []}, "not_found", "high", 404),
                ("primary has no list field", {}, {"data": []}, "unavailable", "unknown", 404),
                ("unrelated primary", {"pairs": [unrelated]}, {"data": []}, "unavailable", "unknown", 200),
                ("wrong address family", {"pairs": [dict(market, chainId="solana")]}, {"data": []},
                 "unavailable", "unknown", 200),
                ("mixed primary", {"pairs": [None, unrelated, market]}, {}, "ok", "low", 200),
                ("missing fallback list", {"pairs": []}, {"meta": {}}, "unavailable", "unknown", 404),
                ("wrong fallback list type", {"pairs": []}, {"data": {}}, "unavailable", "unknown", 404),
                ("wrong network", {"pairs": []}, {"data": [foreign]}, "unavailable", "unknown", 200),
                ("composite network", {"pairs": []}, {"data": [composite_namespace]},
                 "unavailable", "unknown", 200),
                ("invalid namesake ticker", {"pairs": [invalid_ticker, market]}, {}, "ok", "low", 200),
                ("no fallback relationships", {"pairs": []}, {"data": [no_relationships]},
                 "unavailable", "unknown", 200),
                ("mixed fallback", {"pairs": []}, {"data": [None, foreign] + rows}, "ok", "low", 200),
                ("unrelated primary rescued", {"pairs": [unrelated]}, {"data": rows}, "ok", "low", 200),
            ):
                routes = {ds: ("primary", 200, primary), gt: ("fallback", 200, fallback),
                          sell: ("sell", sell_status, clean if sell_status == 200 else {}),
                          search: ("ticker", 200, {"pairs": []})}
                for tool in ("assess_token_risk", "get_token_liquidity"):
                    result, calls, status = await _evidence_endpoint(surface, tool, address, "ethereum", routes)
                    check("T087 %s %s %s uses target evidence" % (surface, label, tool),
                          status == 200 and ((result.get("risk_level") == risk_level
                              and (market_status == "ok" or not result.get("evidence", {}).get("best_pair")))
                              if tool == "assess_token_risk" else result.get("status") == market_status
                              and (market_status != "ok" or 0 < result.get("liquidity_usd", 0) < 10**10)),
                          str((result.get("status"), result.get("risk_level"), calls)))

            fork_copy = dict(market, chainId="pulsechain")
            routes = {ds: ("primary", 200, {"pairs": [fork_copy]}),
                      "https://api.dexscreener.com/token-pairs/v1/ethereum/" + address: ("home", 200, [market]),
                      sell: ("sell", 200, clean), search: ("ticker", 200, {"pairs": []})}
            result, calls, _ = await _evidence_endpoint(surface, "get_token_liquidity", address, "ethereum", routes)
            check("T087 %s a fork cannot shadow a same-address home pool" % surface,
                  result.get("best_pair_chain") == "ethereum" and calls == ["primary", "home"], str(result))

            flagged = dict(clean, honeypotResult={"isHoneypot": True},
                           holderAnalysis={"holders": 1555, "failed": 1},
                           summary={"risk": "honeypot", "riskLevel": 100})
            pool = market["pairAddress"]
            detail_url = "https://api.geckoterminal.com/api/v2/networks/eth/pools/" + pool
            detail = {"id": "eth_" + pool,
                      "relationships": {
                          "base_token": {"data": {"id": "eth_" + market["baseToken"]["address"].lower()}},
                          "quote_token": {"data": {"id": "eth_" + market["quoteToken"]["address"].lower()}},
                      },
                      "attributes": {"transactions": {"h24": {"sellers": 1000}}}}
            for label, body, expected in (
                ("matching detail", {"data": detail}, "low"),
                ("unscoped detail", {"data": {k: v for k, v in detail.items() if k != "relationships"}},
                 "unknown"),
                ("wrong detail", {"data": dict(detail, id="eth_0x" + "a" * 40)}, "unknown"),
                ("malformed detail", {"data": [detail]}, "unknown"),
            ):
                routes = {ds: ("primary", 200, {"pairs": [market]}), sell: ("sell", 200, flagged),
                          search: ("ticker", 200, {"pairs": []}), detail_url: ("detail", 200, body)}
                result, calls, status = await _evidence_endpoint(surface, "assess_token_risk", address, "ethereum", routes)
                pair = (result.get("evidence") or {}).get("best_pair") or {}
                check("T087 %s %s cannot supply foreign seller evidence" % (surface, label),
                      status == 200 and result.get("risk_level") == expected and calls[-1] == "detail"
                      and pair.get("sellers_24h") == (1000 if expected == "low" else None),
                      str((result.get("risk_level"), calls)))

    asyncio.run(run())


def test_t119_curve_market_never_becomes_a_balance_account():
    import json
    from test_mcp import _t119_curve_archive

    async def run():
        token, url, _, _, _, curve = _t119_curve_archive()
        requests = []

        async def rpc(host, **kwargs):
            packet = json.loads(kwargs["body"])
            requests.append((host, packet))
            if packet["method"] == "eth_chainId":
                result = "0x1"
            elif packet["method"] == "eth_getBlockByNumber":
                result = {"number": "0x106", "hash": "0x" + "ab" * 32}
            else:
                result = "0x%064x" % (100 if packet["params"][0]["data"] == "0x18160ddd" else 0)

            async def text():
                return json.dumps({"jsonrpc": "2.0", "id": packet["id"], "result": result})

            return types.SimpleNamespace(status=200, text=text)

        answer, reads, http = await _evidence_endpoint(
            "MCP", "get_token_liquidity", token, "ethereum", {url: ("market", 200, {"pairs": [curve]})},
            extra={"include_known_address_balances": True}, rpc=rpc)
        reading = answer.get("known_address_balances", {})
        targets = [p["params"][0] for _, p in requests if p["method"] == "eth_call"]
        check("T119 a verified Curve market ID never supplies a pool target to fixed-block RPC",
              http == 200 and reads == ["market"] and answer.get("best_pair_market_id") == curve["pairAddress"]
              and reading.get("status") == "partial" and reading.get("pool_id") is None and len(requests) == 6
              and {host for host, _ in requests} == {"https://rpc.mevblocker.io"}
              and {call["to"] for call in targets} == {token}
              and {call["data"] for call in targets} == {"0x18160ddd", "0x70a08231" + "0" * 64,
                                                         "0x70a08231" + "0" * 60 + "dead"}
              and "address" not in reading["balances"]["pool"], str((reading, requests)))

    asyncio.run(run())



def test_batch_assessment_and_discovery_rest_contract():
    import json
    from unittest.mock import patch

    calls = []
    assessment = {"address": ADDRESS.lower(), "risk_level": "unknown", "risk_score": 12,
                  "evidence": {"chain_searched": "ethereum"}, "signals": [{"name": "Retained warning"}]}
    discovery = {"status": "partial", "scanned": 10, "count": 1, "pools": [{"pool_id": "example"}]}

    class AssessmentScopeError(ValueError):
        pass

    async def assess(addr, chain_hint=None, verbose=False, **options):
        calls.append(("assess", addr, chain_hint, verbose, options))
        if options and risk._canonical_chain(chain_hint) == "bsc":
            raise AssessmentScopeError("Requested bsc; observed ethereum.")
        return assessment

    async def discover(*args, **options):
        calls.append(("discover", args, options))
        return discovery | ({"matched_count": 3} if options else {})

    def invoke(path, *, method="GET", body=None):
        class Request(FakeRequest):
            async def text(self):
                return json.dumps(body)
        reply = asyncio.run(entry.Default().fetch(Request("https://offline.invalid"+path, method=method)))
        return reply.status, json.loads(reply.body)

    path = "/assess/" + ADDRESS
    with (patch.object(risk, "assess", assess), patch.object(risk, "new_pools", discover),
          patch.object(risk, "AssessmentScopeError", AssessmentScopeError, create=True),
          patch.object(entry, "_record", lambda *args: None)):
        for url, kwargs in (
            (path + "?chain_hint=bsc&require_requested_network=true", {}),
            ("/assess", {"method": "POST", "body": {"address": ADDRESS, "chain_hint": "bsc",
                                                    "require_requested_network": True}}),
        ):
            status, body = invoke(url, **kwargs)
            check("batch REST scope refusal retains no foreign top-level facts",
                  status == 422 and body.get("error") == "assessment_scope_unconfirmed"
                  and "risk_level" not in body and "risk_score" not in body)
        for query, strict in (
            ("chain_hint=eth&chain_hint=ethereum&chain=mainnet", False),
            ("chain_hint=ethereum&require_requested_network=false", False),
            ("chain_hint=ethereum&require_requested_network=true", True),
        ):
            status, body = invoke(path + "?" + query)
            forwarded = {"require_requested_network": True} if strict else {}
            check("batch REST preserves legitimate aliases and verified unknown facts",
                  status == 200 and body == assessment and calls[-1][-1] == forwarded)
        for query in ("chain_hint=bsc&chain_hint=ethereum", "chain_hint=base&chain=bsc",
                      "require_requested_network=yes", "chain_hint=eth&require_requested_network=maybe"):
            before = len(calls)
            status, body = invoke(path + "?" + query)
            check("batch REST refuses conflicting selectors and ill-formed opt-ins before engine work",
                  status == 400 and body.get("error") == "invalid_request" and before == len(calls))
        for extra in ({"address": {"secret": True}}, {"chain_hint": {"secret": True}},
                      {"chain_hint": False}, {"require_requested_network": 1},
                      {"chain_hint": "bscx", "require_requested_network": True},
                      {"chain_hint": "base", "chain": "eth"}):
            before = len(calls)
            status, body = invoke("/assess", method="POST", body={"address": ADDRESS, **extra})
            check("batch REST bad POST args are typed, private-safe 400s before engine work",
                  status == 400 and body.get("error") == "invalid_request" and before == len(calls)
                  and "secret" not in str(body) and "strip" not in str(body))
        for url, options in (
            ("/new-pools?chain=base&listing=trending",
             {}),
            ("/new-pools?chain=base&listing=trending&min_liquidity_usd=0&min_volume_24h_usd=15.25"
             "&require_activity_both_windows=true",
             {"min_liquidity_usd": 0, "min_volume_24h_usd": 15.25, "require_activity_both_windows": True}),
        ):
            status, result = invoke(url)
            check("batch REST preserves discovery source coverage, matched rows and no-filter shape",
                  status == 200 and result == discovery | ({"matched_count": 3} if options else {})
                  and calls[-1] == ("discover", ("base", 10, "trending"), options))
        for query in ("min_liquidity_usd=-1", "min_liquidity_usd=", "min_volume_24h_usd=inf",
                      "require_activity_both_windows=perhaps", "min_volume_24h_usd=1&min_volume_24h_usd=2"):
            before = len(calls)
            status, result = invoke("/new-pools?" + query)
            check("batch REST invalid discovery filters make no engine call",
                  status == 400 and result.get("error") == "invalid_request" and before == len(calls))



def test_batch_browser_routes_and_discovery_attribution():
    from importlib.util import module_from_spec, spec_from_file_location
    import json
    from unittest.mock import patch

    routes = {"home": "/", "checker": "/honeypot-check", "discovery": "/tools/find-new-hot-pools"}
    worker = entry.Default()
    html = {}
    for name, path in routes.items():
        reply = asyncio.run(worker.fetch(FakeRequest("https://vetagent.dev" + path)))
        check("batch browser opens the actual " + name + " route",
              reply.status == 200 and "text/html" in reply.headers["content-type"])
        html[name] = reply.body
    runner = os.path.join(ROOT, "tests", "fixtures", "batch_web_contract.cjs")
    result = subprocess.run(["node", runner], input=json.dumps(html), encoding="utf-8",
                            capture_output=True, timeout=30)
    check("batch browser test exercises the three public routes with served scripts",
          result.returncode == 0, result.stdout + result.stderr)

    spec = spec_from_file_location("batch_usage_classifier", os.path.join(ROOT, "bench", "usage.py"))
    usage = module_from_spec(spec)
    spec.loader.exec_module(usage)
    captured = []

    class Request(FakeRequest):
        async def json(self):
            return {"jsonrpc": "2.0", "id": 203, "method": "tools/call",
                    "params": {"name": "find_new_hot_pools", "arguments": {"chain": "base"}}}

    async def local_discovery(*args, **kwargs):
        return {"status": "ok", "scanned": 0, "count": 0, "pools": []}

    common = {"origin": "https://vetagent.dev", "user-agent": "Mozilla/5.0"}
    try_headers = [common | {"x-mcp-client": "vetagent-landing-demo"}, common,
                   common | {"origin": "https://independent-client.example"}]
    with (patch.object(risk, "new_pools", local_discovery),
          patch.object(entry, "_record", lambda env, blobs, doubles: captured.append(blobs))):
        for headers in try_headers:
            response = asyncio.run(worker.fetch(Request("https://vetagent.dev/mcp", method="POST", headers=headers)))
            check("batch browser discovery uses the ordinary worker tool path", response.status == 200)
    clients = [row[3] for row in captured if row[0:2] == ["tools/call", "find_new_hot_pools"]]
    check("batch browser discovery tag and same-origin fallback are excluded from external usage",
          clients == ["vetagent-landing-demo", "vetagent-landing-demo", "mozilla"]
          and [usage.is_self(client) for client in clients] == [True, True, False], str(clients))


def _usage_request(body=None, *, path=None, headers=None, country="US"):
    """Synthetic requests with explicit headers, independent of the older UA fixture."""
    class Request(FakeRequest):
        async def json(self):
            return body

    if headers is None:
        headers = {"user-agent": "curl/8.0"}
    req = Request("https://offline.invalid" + (path or "/mcp"), method="GET" if path else "POST",
                  headers={"accept": "application/json", **headers})
    req.cf = FakeCf(country)
    return req


def _usage_capture(requests, *, outcome=None, sink="write", limited=False):
    """Observe both sides of _record. Fake the database binding, never the router."""
    from unittest.mock import patch

    before, points, responses = [], [], []
    record = entry._record

    def observe(env, blobs, doubles):
        before.append((list(blobs), list(doubles)))
        record(env, blobs, doubles)

    def write(point):
        points.append(point)
        if sink == "refuse":
            raise RuntimeError("offline refusal")

    async def pools(*args, **kwargs):
        if args[0] == "bad-input":
            raise ValueError("synthetic error")
        return {"status": "partial", "count": 0, "pools": []} if outcome is None else outcome

    async def assess(*args, **kwargs):
        return {"risk_level": "medium"} if outcome is None else outcome

    async def liquidity(*args, **kwargs):
        return {"status": "ok"} if outcome is None else outcome

    worker = entry.Default()
    worker.env = types.SimpleNamespace(ANALYTICS=None if sink == "absent" else
                                       types.SimpleNamespace(writeDataPoint=write))
    if limited:
        worker.env.CALL_LIMITER = _Limiter(allow=0)

    async def visit():
        for req in requests:  # Same task, even across a handshake and the next request.
            response = await worker.fetch(req)
            responses.append((response.status, response.headers, response.body))

    js = types.SimpleNamespace(Object=types.SimpleNamespace(fromEntries=dict))
    ffi = types.SimpleNamespace(to_js=lambda obj, dict_converter: dict_converter(obj))
    with (patch.dict(sys.modules, {"js": js, "pyodide.ffi": ffi}), patch.dict(risk._ONCHAIN),
          patch.object(entry, "_record", observe), patch.object(risk, "new_pools", pools),
          patch.object(risk, "assess", assess), patch.object(risk, "liquidity", liquidity)):
        asyncio.run(visit())
    expected = [{"blobs": b, "doubles": d, "indexes": b[:1]} for b, d in before]
    check("F2 single submission per event with matching sampling index",
          points == ([] if sink == "absent" else expected))
    return before, responses


def _usage_message(method, params=None):
    return {"jsonrpc": "2.0", "id": 7, "method": method, "params": {} if params is None else params}


def _usage_row(method, tool="", verdict="", client="curl", *, country="US", why="", error=False):
    return ([method, tool, verdict, client, country, why], [1.0, float(error)])


def _risk_failure(code):
    return (["tools/call", "assess_token_risk", "", "curl", "US", ""], [1.0, 1.0, float(code)])


def test_usage_writer_bounds_methods_tools_and_index():
    call, risk_tool = "tools/call", "assess_token_risk"
    discovery = "find_new_hot_pools"
    params = {"name": risk_tool, "arguments": {"address": "synthetic"}}
    msg = _usage_message
    rows = [
        (msg("initialize"), _usage_row("initialize")),
        (msg("ping", params), _usage_row("ping")),
        (msg("server/discover"), _usage_row("server/discover", error=True)),
        (msg("tools/list", params), _usage_row("tools/list")),
        ({"jsonrpc": "2.0", "method": "notifications/initialized"}, _usage_row("notifications/initialized")),
        ({"jsonrpc": "2.0", "method": call, "params": params}, _usage_row(call)),
        (msg(call, params), _usage_row(call, risk_tool, "medium")),
        (msg(call, {"name": discovery}), _usage_row(call, discovery, "partial")),
        (msg(call, {"name": "get_token_liquidity"}), _usage_row(call, "get_token_liquidity", "ok")),
        (msg(call, {"name": risk_tool, "arguments": ["opaque"]}), _risk_failure(101)),
    ]
    for method in ("http", "ping?opaque", call + " " * 32 + "opaque", "notifications/opaque",
                   "tools/CALL", ["ping"], {"method": call}, 5, ""):
        rows.append((msg(method, params), _usage_row("?", error=True)))
    for bad in ({}, ["opaque"], 5, {"name": []}, {"name": {"name": risk_tool}},
                {"name": risk_tool + " " * 32 + "opaque"}, {"name": "unknown-tool"}):
        rows.append((msg(call, bad), _usage_row(call, error=True)))
    for size in (1, entry.MAX_BATCH):
        requests = []
        for i in range(0, len(rows), size):
            items = [m for m, _ in rows[i:i + size]]
            requests.append(_usage_request(items[0] if size == 1 else items))
        captured, _ = _usage_capture(requests)
        check("F2 one row per recognized or rejected message size %d" % size, len(captured) == len(rows))
        for i, (_, expected) in enumerate(rows):
            check("F2 method and tool projection size %d case %d" % (size, i),
                  i < len(captured) and captured[i] == expected)
    # An internal recording helper cannot turn an arbitrary method or name into a real call.
    from unittest.mock import patch
    with patch.object(entry, "_record") as record:
        worker = entry.Default()
        req = _usage_request()
        worker._record_call(req, "http", risk_tool, "medium", {})
        worker._record_call(req, "ping", risk_tool, "medium", {})
        worker._record_call(req, call, ["opaque"], "medium", {})
        worker._record_call(req, call, risk_tool, "opaque", {})
        check("F2 internal MCP helper cannot inject HTTP methods, tools or free text",
              [(x.args[1], x.args[2]) for x in record.call_args_list] ==
              [_usage_row("?"), _usage_row("ping"), _usage_row(call), _usage_row(call, risk_tool)])
        record.reset_mock()
        worker._record_http(req, "opaque", {"risk_level": "medium"})
        worker._record_http_error(req, ["opaque"])
        check("F2 internal HTTP helper cannot invent tools or outcomes",
              [(x.args[1], x.args[2]) for x in record.call_args_list] ==
              [_usage_row("http"), _usage_row("http", error=True)])


def test_usage_writer_keeps_known_clients_and_reader_domains():
    from importlib.util import module_from_spec, spec_from_file_location
    from unittest.mock import patch

    spec = spec_from_file_location("usage_writer_reader", os.path.join(ROOT, "bench", "usage.py"))
    usage = module_from_spec(spec)
    spec.loader.exec_module(usage)
    ordinary = {"claude-code", "curl", "python-requests", "unknown", "node", "undici", "mozilla",
                "python-httpx", "python-httpx2", "go-http-client", "bun"}
    check("F2 ordinary client labels match historical ambiguity rules", ordinary == usage.AMBIGUOUS_CLIENTS)
    actor = "apify-vetagent"
    smoke, manual, demo = "vetagent-ci-smoke", "vetagent-manual-probe", "vetagent-landing-demo"
    own = {smoke, manual, demo, "vetagent-check-page", "vetagent-bench", "vetagent-contract-test",
           "vetagent-apify-demo", "vetagent-apify-local", "vetagent-apify-owner"}
    known = sorted(own | ordinary | {actor})
    opaque = "opaque-" + "q" * 32
    unknown = ("integrator-fixture", "curl-opaque", "curl/1.0", actor + "?opaque", actor + " " * 32 + "x",
               "outside-" + smoke, ["curl"], {"name": "curl"}, opaque + "a", opaque + "b")
    other_self = ["vetagent-" + opaque, smoke + "?opaque", smoke + "/1.0", "growth-os-" + opaque,
                  "growth-os-other"]
    headers = [{"x-mcp-client": value, "user-agent": "Mozilla/5.0"}
               for value in [*known, *unknown, *other_self]]
    discovery = "find_new_hot_pools"
    for method in ("http", "tools/call"):
        body = _usage_message("tools/call", {"name": discovery})
        captured, _ = _usage_capture([_usage_request(body, path="/new-pools" if method == "http" else None,
                                                   headers=h) for h in headers])
        check("F2 tool counts survive attribution filtering", len(captured) == len(headers))
        expected = known + [""] * len(unknown)
        for i, name in enumerate(expected):
            check("F2 exact label or empty on real tool case %d" % i,
                  i < len(captured) and captured[i] == _usage_row(method, discovery, "partial", name))
        buckets = [b[3] for b, _ in captured[len(expected):]]
        check("F2 distinct fixed self buckets protect arbitrary suffixes and exact CI exclusion",
              len(buckets) == 5 and buckets[0] == buckets[1] == buckets[2] != buckets[3] == buckets[4]
              and all(isinstance(c, str) and c.startswith("vetagent-") and c not in own and "opaque" not in c
                      for c in buckets))
        labels = [b[3] for b, _ in captured]
        if not all(isinstance(c, str) for c in labels):
            check("F2 reader requires scalar labels", False)
            continue
        check("F2 self classification matches both historical and operational predicates",
              [usage.is_self(c) for c in labels] == [c.startswith(("vetagent-", "growth-os-")) for c in labels]
              == [c in own for c in expected] + [True] * 5
              and [c for c in labels if c in usage.PRODUCTION_EXCLUDED_CLIENTS] == [smoke])
        groups = [dict(storage_schema="legacy-v1", client=b[3], tool=b[1], n=2, days=2) for b, _ in captured]
        with patch.object(usage, "query", return_value={"data": groups}):
            tools = usage.tool_callers(None, None, "INTERVAL '14' DAY")
        check("F2 reader excludes unnamed and self calls without pooling new callers",
              tools is not None and {c: (v["ambiguous"], v["n"]) for c, v in tools}
              == {c: (c in ordinary, 2) for c in ordinary | {actor}})


def test_usage_writer_precedence_and_handshake_isolation():
    actor, manual = "apify-vetagent", "vetagent-manual-probe"
    own = "https://vetagent.dev"
    demo = "vetagent-landing-demo"
    ua = {"user-agent": "curl/8.0"}
    cases = [
        ({}, ""),
        ({"user-agent": ""}, ""),
        ({"user-agent": "unknown"}, "unknown"),
        ({"user-agent": "somebodys-bot/1.0"}, ""),
        ({"user-agent": "curl/8.14.1 (opaque)"}, "curl"),
        ({"user-agent": "Mozilla/5.0 (opaque) Browser/1.0"}, "mozilla"),
        ({"user-agent": "python-requests/2.3"}, "python-requests"),
        ({"user-agent": "curl/opaque"}, ""),
        ({"user-agent": "curl/8.1?opaque"}, ""),
        ({"user-agent": "curl-opaque/8.1"}, ""),
        ({"user-agent": manual + "/1.0"}, manual),
        ({"x-mcp-client": "integrator-fixture", **ua}, ""),
        ({"x-mcp-client": actor, **ua}, actor),
        ({"x-mcp-client": "integrator-fixture", "origin": own, **ua}, demo),
        ({"x-mcp-client": actor, "referer": own + "/?opaque", **ua}, demo),
        ({"x-mcp-client": manual, "origin": own, **ua}, manual),
        ({"origin": own + ".invalid", **ua}, "curl"),
        ({"referer": own + ":443@elsewhere.invalid/page", **ua}, "curl"),
        ({"referer": own + "?opaque", **ua}, demo),
        ({"origin": "https://www.vetagent.dev", **ua}, demo),
        ({"referer": "https://vetagent.fixture.workers.dev/path", **ua}, demo),
    ]
    for path, verdict in (("/new-pools", "partial"), ("/new-pools?chain=bad-input", "")):
        captured, replies = _usage_capture([_usage_request(path=path, headers=h) for h, _ in cases])
        check("F2 HTTP preserves status and event counts", len(captured) == len(cases)
              and [r[0] for r in replies] == [200 if verdict else 400] * len(cases))
        for i, (_, client) in enumerate(cases):
            check("F2 HTTP attribution error %d case %d" % (not verdict, i), i < len(captured) and
                  captured[i] == _usage_row("http", "find_new_hot_pools", verdict, client, error=not verdict))

    for bad_ua in (["curl"], {"name": actor}):
        try:
            captured, replies = _usage_capture([_usage_request(path="/new-pools", headers={"user-agent": bad_ua})])
        except AttributeError:
            captured, replies = [], []
        check("F2 non-string agent cannot interrupt HTTP or become a label",
              captured == [_usage_row("http", "find_new_hot_pools", "partial", "")]
              and [r[0] for r in replies] == [200])

    def init(name):
        return _usage_message("initialize", {"clientInfo": {"name": name, "version": "opaque"}})
    ping = _usage_message("ping")
    requests = [_usage_request([init(actor), ping, init("opaque"), ping], headers=ua),
                _usage_request(init(actor), headers={"x-mcp-client": manual, **ua}),
                _usage_request(init(actor + " " * 32 + "suffix"), headers=ua),
                _usage_request(init({"name": actor}), headers=ua),
                _usage_request(init(["curl"]), headers=ua),
                _usage_request(init("python-requests"), headers=ua),
                _usage_request(ping, headers=ua), _usage_request(path="/new-pools", headers=ua)]
    captured, _ = _usage_capture(requests)
    check("F2 initialize uses exact original name without version and only on that message",
          [(b[0], b[3]) for b, _ in captured] == [
              ("initialize", actor), ("ping", "curl"), ("initialize", ""), ("ping", "curl"),
              ("initialize", manual), ("initialize", ""), ("initialize", ""), ("initialize", ""),
              ("initialize", "python-requests"), ("ping", "curl"), ("http", "curl")])
    malformed = [_usage_message("initialize", {"clientInfo": bad}) for bad in (["curl"], 1, {"name": 3})]
    captured, _ = _usage_capture([_usage_request(malformed, headers=ua)])
    check("F2 malformed declarations never fall through to an unrelated product",
          captured == [_usage_row("initialize", client="")] * len(malformed))


def test_usage_writer_preserves_verdict_and_failure_semantics():
    assess, liquidity, discovery = "assess_token_risk", "get_token_liquidity", "find_new_hot_pools"
    for path, tool, field, valid in (
        ("/assess/synthetic", assess, "risk_level", ["low", "medium", "high", "unknown"]),
        ("/liquidity/synthetic", liquidity, "status", ["ok", "unpriced", "unavailable", "not_found", "drained"]),
        ("/new-pools", discovery, "status", ["ok", "partial"]),
    ):
        call = _usage_message("tools/call", {"name": tool, "arguments": {"address": "synthetic"}})
        for i, value in enumerate([*valid, "opaque", ["opaque"], {"label": "opaque"}, "ok?opaque"]):
            captured, replies = _usage_capture([_usage_request(path=path), _usage_request(call)],
                                              outcome={field: value})
            verdict = value if value in valid else ""
            why = {"high": "driver=none", "unknown": "unstated"}.get(verdict, "")
            check("F2 finite outcomes on HTTP and MCP %s case %d" % (tool, i),
                  captured == [_usage_row(m, tool, verdict, why=why) for m in ("http", "tools/call")]
                  and [r[0] for r in replies] == [200, 200])
    call = _usage_message("tools/call", {"name": discovery})
    captured, _ = _usage_capture([_usage_request(path="/assess/synthetic")],
                                 outcome={"risk_level": "high", "driver": {"category": "opaque"}})
    check("F2 a word-shaped free-text driver is still outside the engine vocabulary",
          captured == [_usage_row("http", assess, "high", why="driver=other")])
    headers = {"x-mcp-client": "integrator-fixture", "user-agent": "curl/8.0", "cf-ipcountry": "US"}
    invalid = ["US?opaque", "ABCD", ["US"], 22, "1a", None]
    captured, _ = _usage_capture([_usage_request(call, headers=headers, country=x) for x in invalid])
    check("F2 invalid transport country is unknown and never read from headers",
          captured == [_usage_row("tools/call", discovery, "partial", "", country="??")] * len(invalid))
    requests = [_usage_request(path="/new-pools", headers=headers),
                _usage_request([call, _usage_message("opaque")], headers=headers),
                _usage_request(path="/new-pools?chain=bad-input", headers=headers)]
    rows, good = _usage_capture(requests)
    for sink in ("refuse", "absent"):
        alt, replies = _usage_capture(requests, sink=sink)
        check("F2 unavailable sink leaves responses and sizes unchanged", good == replies and rows == alt
              and len(rows) == 4 and [r[0] for r in replies] == [200, 200, 400])
    limited = {**headers, "cf-connecting-ip": "synthetic"}
    rows, replies = _usage_capture([_usage_request(call, headers=limited),
                                   _usage_request([call], headers=limited),
                                   _usage_request(path="/new-pools", headers=limited)], limited=True)
    check("F2 rejected routes keep error flags and bounded client fields",
          rows == [_usage_row(m, discovery, "", "", error=True) for m in ("tools/call", "tools/call", "http")]
          and [r[0] for r in replies] == [429, 200, 429])


def test_denied_legacy_tool_attribution_uses_the_request_id():
    """The limiter can reject before the legacy dispatcher validates a JSON-RPC id."""
    import json
    from unittest.mock import patch

    actor = "apify-vetagent"
    headers = {"x-mcp-client": actor, "cf-connecting-ip": "synthetic",
               "mcp-protocol-version": "2025-06-18"}
    missing = object()
    ids = [(True, None), (True, 0), (True, 1), (True, 2.5), (True, "sample"),
           (False, {}), (False, []), (False, True), (False, False), (False, missing)]
    for tool, result, outcome in (
        ("assess_token_risk", {"risk_level": "medium"}, "medium"),
        ("get_token_liquidity", {"status": "ok", "comparison_context": []}, "ok"),
        ("find_new_hot_pools", {"status": "partial", "count": 0, "pools": []}, "partial"),
    ):
        args = {} if tool == "find_new_hot_pools" else {"address": "synthetic"}
        messages = []
        for valid, value in ids:
            message = _usage_message("tools/call", {"name": tool, "arguments": args})
            if value is missing:
                del message["id"]
            else:
                message["id"] = value
            messages.append(message)
        for limited in (False, True):
            expected, bodies = [], []
            for valid, value in ids:
                expected.append(_usage_row("tools/call", tool if valid else "",
                                           outcome if valid and not limited else "", actor,
                                           error=limited or (not valid and value is not missing)))
                if limited and valid and tool == "assess_token_risk":
                    expected[-1][1].append(112.0)
                if limited:
                    bodies.append({"jsonrpc": "2.0", "id": None if value is missing else value,
                                   "error": {"code": -32000, "message": "Rate limit exceeded: retry after "
                                             "%d seconds" % entry.RATE_LIMIT_PERIOD_SECONDS}})
                elif value is missing:
                    bodies.append(None)
                elif valid:
                    bodies.append({"jsonrpc": "2.0", "id": value, "result": {"structuredContent": result,
                                   "content": [{"type": "text", "text": json.dumps(result)}]}})
                else:
                    bodies.append({"jsonrpc": "2.0", "id": None, "error": {"code": -32600,
                                   "message": "id must be a string, number or null"}})
            for batch in (False, True):
                tag = "F2 denied %s batch=%d limited=%d" % (tool, batch, limited)
                requests = [_usage_request(m, headers=headers) for m in ([messages] if batch else messages)]
                limiter = _Limiter(allow=0 if limited else len(ids))
                with (patch.object(entry, "_EDGE_COUNTER", limiter),
                      patch.object(mcp_server, "_call_tool", wraps=mcp_server._call_tool) as dispatch):
                    rows, replies = _usage_capture(requests)
                check(tag + " limiter and dispatch effects",
                      limiter.keys == ["synthetic"] * len(ids) and dispatch.await_count == (0 if limited else 5))
                check(tag + " preserves each message", len(rows) == len(ids))
                for i, row in enumerate(expected):
                    check(tag + " attribution case %d" % i, i < len(rows) and rows[i] == row)
                wire = [[r for r in bodies if r is not None]] if batch else bodies
                codes = [200] if batch else [429 if limited else 202 if r is None else 200 for r in wire]
                check(tag + " response codes and bodies",
                      [r[0] for r in replies] == codes and
                      json.dumps([json.loads(r[2]) if r[2] else None for r in replies], sort_keys=True) ==
                      json.dumps(wire, sort_keys=True))
                if limited and not batch:
                    check(tag + " retry headers", all(h.get("x-vetagent-ratelimit") == "limited" and
                          h.get("retry-after") == str(entry.RATE_LIMIT_PERIOD_SECONDS) for _, h, _ in replies))

        # Even if a future transport supplies a result, the id still belongs to the request.
        with patch.object(entry, "_record") as record:
            worker = entry.Default()
            for message in messages:
                worker._record_message(_usage_request(headers=headers), message,
                                       {"result": {"structuredContent": result}})
            check("F2 denied raw id required even with an apparent result " + tool,
                  [(c.args[1], c.args[2]) for c in record.call_args_list] == [
                      _usage_row("tools/call", tool if valid else "", outcome if valid else "", actor)
                      for valid, _ in ids])


def test_denied_http_attribution_requires_a_routable_assessment():
    import json
    from unittest.mock import patch

    headers = {"cf-connecting-ip": "synthetic", "x-mcp-client": "vetagent-manual-probe"}
    routes = [(method, path, "", "") for method in ("GET", "HEAD", "PUT", "PATCH", "DELETE", "OPTIONS")
              for path in ("/assess", "/assess/", "/assess?query=synthetic", "/assess///?query=synthetic")]
    routes.extend([("POST", "/assess", "assess_token_risk", "medium"),
                   ("POST", "/assess/?query=synthetic", "assess_token_risk", "medium"),
                   ("GET", "/assess/synthetic", "assess_token_risk", "medium"),
                   ("GET", "/liquidity/synthetic", "get_token_liquidity", "ok"),
                   ("GET", "/new-pools", "find_new_hot_pools", "partial"),
                   ("GET", "/new-pools?chain=bad-input", "find_new_hot_pools", "")])
    for limited in (False, True):
        read_body = []

        async def text():
            read_body.append(True)
            return json.dumps({"address": "synthetic"})

        requests, expected, statuses, bodies = [], [], [], []
        for method, path, tool, outcome in routes:
            req = _usage_request(path=path, headers=headers)
            req.method, req.text = method, text
            requests.append(req)
            if method == "OPTIONS":
                statuses.append(204)
                bodies.append(None)
                continue
            if limited or tool:
                expected.append(_usage_row("http", tool, "" if limited else outcome, "vetagent-manual-probe",
                                           error=limited or not outcome))
            if limited:
                statuses.append(429)
                bodies.append({"error": "rate_limited",
                               "detail": "Too many calls; retry after %d seconds." % entry.RATE_LIMIT_PERIOD_SECONDS})
            elif not tool:
                statuses.append(404)
                bodies.append({"error": "not_found", "detail": "Not Found"})
            else:
                statuses.append(200 if outcome else 400)
                bodies.append({"medium": {"risk_level": "medium"}, "ok": {"status": "ok"},
                               "partial": {"status": "partial", "count": 0, "pools": []},
                               "": {"error": "invalid_request", "detail": "synthetic error"}}[outcome])
        limiter = _Limiter(allow=0 if limited else len(routes))
        with (patch.object(entry, "_EDGE_COUNTER", limiter),
              patch.object(mcp_server, "_assess_request", wraps=mcp_server._assess_request) as assess):
            rows, replies = _usage_capture(requests)
        tag = "F2 denied HTTP limited=%d" % limited
        check(tag + " limiter, dispatch and body reads", limiter.keys == ["synthetic"] * 26
              and assess.await_count == (0 if limited else 3) and len(read_body) == (0 if limited else 2))
        check(tag + " statuses and bodies", [r[0] for r in replies] == statuses
              and [json.loads(r[2]) if r[2] else None for r in replies] == bodies)
        check(tag + " retry headers", all(h.get("x-vetagent-ratelimit") == "limited" and
              h.get("retry-after") == str(entry.RATE_LIMIT_PERIOD_SECONDS) for s, h, _ in replies if s == 429))
        check(tag + " preserves event count", len(rows) == len(expected))
        for i, row in enumerate(expected):
            check(tag + " attribution case %d" % i, i < len(rows) and rows[i] == row)


def test_denied_non_calls_cannot_add_a_day_to_the_historical_reader():
    """No new day of tool use for a denied message that could not have named a tool."""
    from importlib.util import module_from_spec, spec_from_file_location
    from unittest.mock import patch

    spec = spec_from_file_location("denied_usage", os.path.join(ROOT, "bench", "usage.py"))
    usage = module_from_spec(spec)
    spec.loader.exec_module(usage)
    actor, tool = "apify-vetagent", "assess_token_risk"
    headers = {"x-mcp-client": actor, "cf-connecting-ip": "synthetic"}
    call = _usage_message("tools/call", {"name": tool, "arguments": {"address": "synthetic"}})
    first = []
    for outcome in ("low", "medium"):
        rows, _ = _usage_capture([_usage_request(call, headers=headers)], outcome={"risk_level": outcome})
        first.extend(rows)
    rejected, _ = _usage_capture([_usage_request(dict(call, id=False), headers=headers),
                                  _usage_request(path="/assess", headers=headers),
                                  _usage_request(call, headers=headers)], limited=True)
    check("F2 denied frozen reader day controls present", len(first) == 2 and len(rejected) == 3)
    for i, expected in enumerate(("NEAR", "NEAR", "YES")):
        # Apply the existing SQL tool filter before passing each query's aggregates to its reader.
        profile = [dict(storage_schema="legacy-v1", client=b[3], verdict=b[2], country=b[4], method=b[0],
                        day="2026-01-01" if j < 2 else "2026-01-02", hour=3, n=1)
                   for j, (b, _) in enumerate(first + rejected[i:i + 1]) if b[1] == tool]
        groups = [dict(storage_schema="legacy-v1", client=actor, tool=tool,
                       days=len({r["day"] for r in profile}), n=len(profile))]
        with patch.object(usage, "query", side_effect=[{"data": groups}, {"data": profile}]):
            tools = usage.tool_callers(None, None, "INTERVAL '14' DAY")
            result = usage.caller_profile(None, None, "INTERVAL '14' DAY", tools)
        check("F2 denied legacy second-day attribution control %d" % i,
              usage.gate_verdict(tools, result)[0] == expected)


def test_t169_stateless_http_requests():
    """Drive the actual dispatcher with no session, no upstream traffic and no raw diagnostics."""
    import base64
    import json
    from unittest.mock import AsyncMock, patch

    version = "2026-07-28"
    prefix = "io.modelcontextprotocol/"
    protocol, capabilities = prefix + "protocolVersion", prefix + "clientCapabilities"
    marker = "private-field"
    metadata = {protocol: version, capabilities: {}, prefix + "clientInfo": {"name": marker, "version": marker}}
    rows = []
    limiter = _Limiter(1000)
    worker = entry.Default()
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)
    assess = AsyncMock(return_value={"risk_level": "unknown", "evidence": {}})
    liquidity = AsyncMock(return_value={"status": "unpriced"})
    pools = AsyncMock(return_value={"items": []})
    tool = "assess_token_risk"

    def packet(method="tools/call", name=tool, arguments=None):
        params = {"_meta": dict(metadata)}
        headers = {"mcp-protocol-version": version, "mcp-method": method}
        if method == "tools/call":
            params.update(name=name, arguments={} if arguments is None else arguments)
            headers["mcp-name"] = name
        return {"jsonrpc": "2.0", "id": 0, "method": method, "params": params}, headers

    def encoded(name):
        return "=?base64?" + base64.b64encode(name.encode()).decode() + "?="

    async def post(body, headers):
        request = FakeRequest("https://example.invalid/mcp", "POST", {
            "cf-connecting-ip": "fixture", "user-agent": "fixture/1",
            "accept": "application/json, text/event-stream", **headers})
        request.json = AsyncMock(return_value=body)
        response = await worker.fetch(request)
        data = json.loads(response.body) if response.body else {}
        return response, data if isinstance(data, dict) else {}

    def counts():
        return len(rows), len(limiter.keys), assess.await_count, liquidity.await_count, pools.await_count

    async def reject(label, body, headers, code, status=400):
        before = counts()
        response, data = await post(body, headers)
        check("T169 rejects " + label, response.status == status and
              (code is None or data.get("error", {}).get("code") == code) and
              "result" not in data and marker not in (response.body or "") and before == counts())
        return data

    async def exercise():
        preflight = await worker.fetch(FakeRequest("https://example.invalid/mcp", "OPTIONS"))
        allowed = preflight.headers.get("access-control-allow-headers", "").lower().replace(" ", "").split(",")
        check("T169 allows browser headers", preflight.status == 204 and
              {"mcp-method", "mcp-name", "mcp-protocol-version", "x-mcp-client"} <= set(allowed))

        body, headers = packet("tools/list")
        body["params"]["_meta"] = {protocol: version, capabilities: {}}
        response, data = await post(body, {k.title(): v for k, v in headers.items()})
        listing = data.get("result", {})
        check("T169 pinned list needs no handshake or clientInfo", response.status == 200 and
              response.headers.get("mcp-protocol-version") == version and data.get("id") == 0 and
              listing.get("tools") == mcp_server.TOOLS and len(listing.get("tools", [])) == 3)
        check("T169 listing is not tool usage", counts() == (1, 0, 0, 0, 0) and rows[0][0][:2] == ["tools/list", ""])

        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": version, "clientInfo": {"name": "handshake", "version": "1"}}}
        old, data = await post(init, {"mcp-protocol-version": "unsupported"})
        legacy = data.get("result", {})
        check("T169 old initialization negotiates only a legacy version", old.status == 200 and
              version not in mcp_server.SUPPORTED_PROTOCOLS and legacy.get("protocolVersion") == "2025-06-18"
              and "resultType" not in legacy)
        identity = legacy.get("serverInfo")
        check("T169 listing includes response metadata", listing.get("resultType") == "complete" and
              listing.get("_meta") == {prefix + "serverInfo": identity})

        body, headers = packet("server/discover")
        body["id"] = "discover"
        declared = mcp_server.declared_client()
        before = len(rows)
        response, data = await post(body, headers)
        discovery = data.get("result", {})
        check("T169 discovery shares real server guidance without initialization", response.status == 200 and
              data.get("id") == "discover" and version in discovery.get("supportedVersions", []) and
              discovery.get("instructions") == legacy["instructions"] and
              discovery.get("capabilities") == legacy["capabilities"] and discovery.get("resultType") == "complete" and
              discovery.get("_meta") == {prefix + "serverInfo": identity} and marker not in response.body and
              mcp_server.declared_client() == declared)
        check("T169 discovery stays separate from usage and the preceding handshake",
              len(rows) == before + 1 and rows[-1][0][:4] == ["server/discover", "", "", ""] and not limiter.keys)
        for method in ("ping", "logging/setLevel", "resources/subscribe", "resources/unsubscribe", "initialize"):
            retired, mirrors = packet(method)
            if method.startswith("resources/"):
                retired["params"]["uri"] = "fixture:offline"
            if method == "logging/setLevel":
                retired["params"]["level"] = "info"
            data = await reject("removed " + method, retired, mirrors, -32601, 404)
            check("T169 retired request has only the matching id and error " + method,
                  set(data) == {"jsonrpc", "id", "error"} and data["jsonrpc"] == "2.0" and
                  type(data["id"]) is int and data["id"] == retired["id"] and
                  not {"cacheScope", "ttlMs", "_meta", "resultType"}.intersection(data["error"]))
        response, data = await post(*packet("tools/list"))
        check("T169 list still available after unavailable methods", response.status == 200 and
              data.get("result", {}).get("tools") == mcp_server.TOOLS)

        for name, engine in [(tool, assess), ("get_token_liquidity", liquidity), ("find_new_hot_pools", pools)]:
            arguments = {"chain": "base"} if engine is pools else {"address": ADDRESS}
            body, headers = packet(name=name, arguments=arguments)
            headers.update({"origin": "https://app.example:8443", "x-mcp-client": entry.LANDING_CLIENT,
                            "mcp-name": encoded(name)})
            before, limits, executions = len(rows), len(limiter.keys), engine.await_count
            response, data = await post(body, headers)
            result = data.get("result", {})
            check("T169 direct tool with mirrored encoded name " + name, response.status == 200 and
                  result.get("resultType") == "complete" and result.get("_meta") == {prefix + "serverInfo": identity} and
                  result.get("structuredContent") and json.loads(result["content"][0]["text"]) == result["structuredContent"]
                  and engine.await_count == executions + 1 and marker not in response.body)
            check("T169 one limit and one self-attributed row " + name, response.headers.get("x-vetagent-ratelimit") == "ok"
                  and len(limiter.keys) == limits + 1 and len(rows) == before + 1 and
                  rows[-1][0][:2] == ["tools/call", name] and rows[-1][0][3] == entry.LANDING_CLIENT and
                  len(rows[-1][0]) == 6 and rows[-1][1] == [1.0, 0.0])

        for name, arguments in [(tool, {"address": ADDRESS, "require_requested_network": marker}),
                                ("get_token_liquidity", {"address": ADDRESS, "market_ref": marker}),
                                ("find_new_hot_pools", {"min_volume_24h_usd": marker})]:
            before = counts()
            body, headers = packet(name=name, arguments=arguments)
            response, data = await post(body, {**headers, "x-mcp-client": marker})
            result = data.get("result", {})
            check("T169 invalid arguments still return a completed tool error " + name,
                  response.status == 200 and result.get("resultType") == "complete" and result.get("isError") is True
                  and "structuredContent" not in result and marker not in response.body and
                  counts() == (before[0] + 1, before[1] + 1, *before[2:]) and
                  rows[-1] == (["tools/call", name, "", "", "??", ""],
                               [1.0, 1.0, 106.0] if name == tool else [1.0, 1.0]))

        assess.side_effect = risk.AssessmentScopeError("base", None, "unconfirmed")
        response, data = await post(*packet(arguments={"address": ADDRESS, "chain_hint": "base",
                                                       "require_requested_network": True}))
        result = data.get("result", {})
        check("T169 strict refusal remains a complete tool error", response.status == 200 and
              result.get("isError") is True and result.get("resultType") == "complete" and
              result.get("_meta") == {prefix + "serverInfo": identity} and "structuredContent" not in result and
              "assessment_scope_unconfirmed" in result["content"][0]["text"] and rows[-1][1] == [1.0, 1.0, 109.0])
        assess.side_effect = None

        body, headers = packet()
        for field in headers:
            await reject("missing " + field, body, {k: v for k, v in headers.items() if k != field}, -32020)
            await reject("mismatched " + field, body, {**headers, field: headers[field].upper() + "X"}, -32020)
        for index, name in enumerate([tool.upper(), encoded(tool.upper()), encoded(tool).replace("base64", "BASE64"),
                                      "=?base64?bad!?=", "=?base64?/w==?=", " " + tool]):
            await reject("bad name mirror %d" % index, body, {**headers, "mcp-name": name}, -32020)
        for index, name in enumerate([encoded(tool), "\u2603", "a\nb"]):
            named, mirrored = packet(name=name)
            await reject("unsafe plain name %d" % index, named, mirrored, -32020)
            await reject("encoded unknown name %d" % index, named, {**mirrored, "mcp-name": encoded(name)}, -32602)
        await reject("unregistered tool", *packet(name=marker), -32602)
        await reject("unimplemented method", *packet(marker), -32601, 404)
        for method, key in [("resources/read", "uri"), ("prompts/get", "name")]:
            named, mirrored = packet(method)
            named["params"][key] = marker
            await reject("missing name for " + method, named, mirrored, -32020)
            await reject("unsupported " + method, named, {**mirrored, "mcp-name": marker}, -32601, 404)

        for index, origin in enumerate(["null", "http://app.example", "https://app.example/",
                                        "https://app.example:99999", "https://a.example https://b.example",
                                        "https://app.example?x", "https://app.example#x", "https://a@b.example",
                                        "https://app.example\n", "https://.bad.example", ""]):
            await reject("origin %d" % index, body, {**headers, "Origin": origin}, None, 403)
        for index, bad in enumerate([None, False, 1.2, {}, []]):
            await reject("invalid id %d" % index, {**body, "id": bad}, headers, -32600)
        for index, bad in enumerate([[], [body], None, {}, {"jsonrpc": "2.0", "id": 1, "result": {}},
                                     {**body, "result": {}}, {**body, "error": {}}, {**body, "jsonrpc": "1.0"},
                                     {**body, "method": []}]):
            await reject("invalid envelope %d" % index, bad, headers, -32600)
        for index, params in enumerate([None, [], {}, {"_meta": []}, {"_meta": {protocol: version}},
                                        {"_meta": {capabilities: {}}}, {"_meta": {**metadata, capabilities: []}},
                                        {**body["params"], "arguments": []}, {**body["params"], "name": None}]):
            await reject("invalid parameters %d" % index, {**body, "params": params}, headers, -32602)
        future, mirrors = packet()
        mirrors["mcp-protocol-version"] = future["params"]["_meta"][protocol] = "2099-01-01"
        data = await reject("unsupported modern revision", future, mirrors, -32022)
        detail = data.get("error", {}).get("data", {})
        check("T169 modern negotiation describes available versions", detail.get("requested") == "2099-01-01"
              and version in detail.get("supported", []) and "2099-01-01" not in detail["supported"])

        legacy_call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool}}
        await reject("modern metadata without headers", body, {}, -32020)
        await reject("modern metadata with old header", body, {"mcp-protocol-version": "2025-06-18"}, -32020)
        await reject("modern metadata with old version and routing headers", body,
                     {**headers, "mcp-protocol-version": "2025-06-18"}, -32020)
        await reject("mixed batch before legacy dispatch", [legacy_call, body], {}, -32600)
        await reject("batch with modern headers", [legacy_call], headers, -32600)
        await reject("legacy batch with a routing header", [legacy_call], {"Mcp-Method": "tools/call"}, -32600)

        note = {k: v for k, v in body.items() if k != "id"}
        for index, (message, mirrored, status) in enumerate([
                (note, headers, 202), ({**note, "params": []}, headers, 400),
                ({**note, "jsonrpc": "1.0"}, headers, 400),
                (note, {**headers, "mcp-method": "ping"}, 400)]):
            before = counts()
            response, _ = await post(message, mirrored)
            check("T169 dropped notification %d is bodyless and inert" % index,
                  response.status == status and not response.body and counts() == before)

        before = counts()
        limiter.allow = len(limiter.keys)
        response, data = await post(body, headers)
        check("T169 modern rate refusal reuses the original throttle", response.status == 429 and
              response.headers.get("retry-after") == str(entry.RATE_LIMIT_PERIOD_SECONDS) and
              response.headers.get("mcp-protocol-version") == version and data["error"]["code"] == -32000 and
              counts() == (before[0] + 1, before[1] + 1, *before[2:]) and rows[-1][1] == [1.0, 1.0, 112.0])
        limiter.allow += 10
        response, data = await post(legacy_call, {})
        check("T169 legacy call after modern traffic has no inherited metadata", response.status == 200 and
              "structuredContent" in data["result"] and "_meta" not in data["result"] and "resultType" not in data["result"]
              and rows[-1][0][3] == "")
        response, _ = await post([legacy_call], {"mcp-protocol-version": "2025-03-26"})
        check("T169 old batches still work", response.status == 200 and len(json.loads(response.body)) == 1)
        check("T169 caller fields and query data stay out of telemetry",
              marker not in repr(rows) and ADDRESS not in repr(rows))

        malformed, mirrored = packet(arguments={"address": ADDRESS})
        malformed["params"]["_meta"][capabilities] = []
        await reject("client capabilities array on a known tool", malformed, mirrored, -32602)

    with patch.object(entry, "_record", lambda env, blobs, doubles: rows.append((blobs, doubles))), \
            patch.object(risk, "assess", assess), patch.object(risk, "liquidity", liquidity), \
            patch.object(risk, "new_pools", pools):
        asyncio.run(exercise())


def test_t170_only_modern_discovery_and_tool_lists_have_private_zero_ttl():
    """The SDK validates these fields after a successful HTTP response."""
    import json
    from unittest.mock import AsyncMock, patch

    worker = entry.Default()
    version = "2026-07-28"

    def post(method, modern=True):
        params, headers = {}, {}
        if modern:
            params["_meta"] = {"io.modelcontextprotocol/protocolVersion": version,
                               "io.modelcontextprotocol/clientCapabilities": {}}
            headers = {"mcp-protocol-version": version, "mcp-method": method}
        if method == "tools/call":
            headers["mcp-name"] = "assess_token_risk"
            params.update(name=headers["mcp-name"], arguments={"address": ADDRESS})
        request = FakeRequest("https://example.invalid/mcp", "POST", headers)
        request.json = AsyncMock(return_value={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        response = asyncio.run(worker.fetch(request))
        return response.status, json.loads(response.body)

    def unhinted(reply):
        return all("ttlMs" not in part and "cacheScope" not in part
                   for part in (reply, reply.get("result", {}), reply.get("error", {})))

    status, init = post("initialize", modern=False)
    check("T170 legacy initialize stays unhinted", status == 200 and "result" in init and unhinted(init))
    status, listed = post("tools/list", modern=False)
    check("T170 legacy tools stay unhinted", status == 200 and unhinted(listed) and
          listed.get("result") == {"tools": mcp_server.TOOLS})
    for method in ("server/discover", "tools/list"):
        status, reply = post(method)
        result = reply.get("result", {})
        check("T170 private integer-zero hints for " + method,
              status == 200 and type(result.get("ttlMs")) is int and result["ttlMs"] == 0 and
              result.get("cacheScope") == "private" and "ttlMs" not in reply and "cacheScope" not in reply)
        check("T170 retains modern declarations for " + method,
              result.get("resultType") == "complete" and
              result.get("_meta") == {"io.modelcontextprotocol/serverInfo": init["result"]["serverInfo"]} and
              (result.get("tools") == listed["result"]["tools"] if method == "tools/list" else
               version in result.get("supportedVersions", []) and
               all(result.get(key) == init["result"][key] for key in ("instructions", "capabilities"))))

    status, reply = post("ping")
    check("T170 modern ping is unavailable", status == 404 and reply.get("id") == 1 and
          reply.get("error", {}).get("code") == -32601 and "result" not in reply and unhinted(reply))
    status, reply = post("ping", modern=False)
    check("T170 classic ping stays unhinted", status == 200 and reply == {"id": 1, "jsonrpc": "2.0", "result": {}}
          and unhinted(reply))
    status, reply = post("unknown")
    check("T170 protocol errors stay unhinted", status == 404 and "error" in reply and unhinted(reply))
    with patch.object(risk, "assess", AsyncMock(side_effect=[{"risk_level": "unknown"}, ValueError("refused")])):
        for failed in (False, True):
            status, reply = post("tools/call")
            result = reply.get("result", {})
            check("T170 tool %s stays unhinted" % ("error" if failed else "result"),
                  status == 200 and unhinted(reply) and result.get("resultType") == "complete" and
                  (result.get("isError") is True if failed else "structuredContent" in result))


def test_t171_modern_origin_precedes_method_redirect_and_body():
    import json
    from unittest.mock import AsyncMock, patch

    version = "2026-07-28"
    method = {"McP-MeThOd": "tools/call"}
    name = {"MCP-NAME": "assess_token_risk"}
    protocol = {"mcp-protocol-version": version}
    modern = {**protocol, **method, **name}
    preflight = {"Access-Control-Request-Headers": "Content-Type, mCp-MeTHod"}
    rejected = {"ORIGIN": "http://example.invalid"}
    permitted = {"Origin": "https://example.invalid"}
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "assess_token_risk", "arguments": {"address": ADDRESS}, "_meta": {
            "io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientCapabilities": {}}}}
    worker = entry.Default()
    limiter, records = _Limiter(20), []
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)
    assess = AsyncMock(return_value={"risk_level": "unknown"})

    def verify(label, verb, headers, status, url="https://example.invalid/mcp", *, reads=0, broken=False):
        request = FakeRequest(url, verb, {"cf-connecting-ip": "fixture", **headers})
        request.json = AsyncMock(return_value=message, side_effect=ValueError("malformed") if broken else None)
        before = (len(limiter.keys), assess.await_count, len(records))
        reply = asyncio.run(worker.fetch(request))
        calls = int(verb == "POST" and status == 200)
        check("T171 " + label + " " + verb,
              reply.status == status and request.json.await_count == reads and
              (len(limiter.keys), assess.await_count, len(records)) == tuple(n + calls for n in before) and
              (not calls or json.loads(reply.body)["result"]["resultType"] == "complete"))

    with patch.object(risk, "assess", assess), \
            patch.object(entry, "_record", lambda *args: records.append(True)):
        for field, mirror in [("version", protocol), ("method", method), ("name", name)]:
            for verb in ("GET", "HEAD", "DELETE", "OPTIONS", "POST"):
                verify("reject before handling " + field, verb, {**mirror, **rejected}, 403)
        for verb in ("GET", "HEAD"):
            verify("reject before redirect", verb, {**protocol, **rejected}, 403, "http://vetagent.dev/mcp/")
        verify("advertised method", "OPTIONS", {**preflight, **rejected}, 403)
        verify("advertised name", "OPTIONS",
               {"access-control-request-headers": "accept, Mcp-Name", **rejected}, 403)
        verify("reject before decoding malformed JSON", "POST", {**modern, **rejected}, 403, broken=True)
        verify("body-only marker", "POST", rejected, 403, reads=1)
        verify("legacy route", "GET", rejected, 405)
        verify("legacy preflight", "OPTIONS", {"access-control-request-headers": "x-mcp-client", **rejected}, 204)
        verify("other path", "GET", {**modern, **rejected}, 200, "https://example.invalid/health")
        for label, origin in [("absent", {}), ("allowed", permitted)]:
            for verb in ("GET", "HEAD", "DELETE"):
                verify(label, verb, {**method, **origin}, 405)
            for verb in ("GET", "HEAD"):
                verify(label + " redirect", verb, {**protocol, **origin}, 308, "http://vetagent.dev/mcp/")
            verify(label + " preflight", "OPTIONS", {**preflight, **origin}, 204)
            verify(label + " explicit", "OPTIONS", {**name, **origin}, 204)
            verify(label + " malformed", "POST", {**modern, **origin}, 400, reads=1, broken=True)
            verify(label + " valid", "POST", {**modern, **origin}, 200, reads=1)


def test_t172_only_a_traditional_initialize_can_offer_the_modern_header_early():
    import json
    from unittest.mock import AsyncMock, patch

    version = "2026-07-28"
    header = {"mcp-protocol-version": version}
    meta = {"io.modelcontextprotocol/protocolVersion": version, "io.modelcontextprotocol/clientCapabilities": {}}
    params = {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "fixture", "version": "1"}}
    init = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": params}
    worker = entry.Default()
    limiter, records = _Limiter(10), []
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)

    def post(message, fields):
        records.clear()
        request = FakeRequest("https://example.invalid/mcp", "POST", {"cf-connecting-ip": "fixture", **fields})
        request.json = AsyncMock(return_value=message)
        reply = asyncio.run(worker.fetch(request))
        return reply.status, reply.headers, json.loads(reply.body) if reply.body else None, tuple(records)

    with patch.object(entry, "_record", lambda env, blobs, doubles: records.append((blobs, doubles))):
        for requested, expected in [("2025-03-26", "2025-03-26"), (version, "2025-06-18")]:
            message = {**init, "id": "offer" if requested == version else 0,
                       "params": {**params, "protocolVersion": requested}}
            reference = post(message, {"mcp-protocol-version": "unnegotiated"})
            status, _, data, rows = reference
            check("T172 classic reference negotiation " + requested, status == 200 and
                  data["result"]["protocolVersion"] == expected and "resultType" not in data["result"] and
                  len(rows) == 1 and rows[0][0][:3] == ["initialize", "", ""] and rows[0][1] == [1.0, 0.0])
            check("T172 early version preserves handshake " + requested,
                  post(message, header) == reference and version not in mcp_server.SUPPORTED_PROTOCOLS)

        def reject(label, message, fields=None, status=400, code=-32602):
            received, _, data, rows = post(message, {**header, **(fields or {})})
            check("T172 no downgrade for " + label, received == status and not rows and not limiter.keys and
                  (not data if code is None else (data or {}).get("error", {}).get("code") == code))

        reject("rejected origin", init, {"Origin": "null"}, status=403, code=None)
        reject("different method", {**init, "method": "tools/list"})
        reject("method mirror", init, {"Mcp-Method": "initialize"})
        reject("name mirror", init, {"MCP-NAME": "fixture"})
        marked = {**init, "params": {**params, "_meta": meta}}
        reject("modern metadata", marked, code=-32020)
        reject("partial modern metadata", {**init, "params": {**params, "_meta": {
            "io.modelcontextprotocol/protocolVersion": version}}})
        reject("modern initialize", marked, {"mcp-method": "initialize"}, status=404, code=-32601)
        reject("batch", [init], code=-32600)
        reject("notification", {key: value for key, value in init.items() if key != "id"}, code=None)
        for index, patch_fields in enumerate([{"id": None}, {"id": True}, {"id": 0.5}, {"id": []},
                                               {"result": {}}, {"error": {}}, {"jsonrpc": "1.0"}]):
            reject("malformed envelope %d" % index, {**init, **patch_fields}, code=-32600)
        for index, invalid in enumerate([None, [], {}, {"protocolVersion": False}, {"protocolVersion": ""}]):
            reject("malformed proposal %d" % index, {**init, "params": invalid})


def test_t173_oversized_batches_do_not_negotiate_or_scan_the_tail():
    import json
    from unittest.mock import AsyncMock, patch

    worker = entry.Default()
    limit = entry.MAX_BATCH
    limiter, records = _Limiter(limit), []
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)
    legacy = [_call(ADDRESS, i) for i in range(limit)]
    last = _call(ADDRESS, limit)
    last["params"]["_meta"] = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                               "io.modelcontextprotocol/clientCapabilities": {}}
    assess = AsyncMock(return_value={"risk_level": "unknown"})

    def post(batch, version=None):
        headers = {"cf-connecting-ip": "fixture"}
        if version:
            headers["mcp-protocol-version"] = version
        request = FakeRequest("https://example.invalid/mcp", "POST", headers)
        request.json = AsyncMock(return_value=batch)
        reply = asyncio.run(worker.fetch(request))
        return reply, json.loads(reply.body)

    with patch.object(entry, "_modern_marker", wraps=getattr(entry, "_modern_marker", None), create=True) as marker, \
            patch.object(entry, "_record", lambda *args: records.append(True)), patch.object(risk, "assess", assess):
        for label, version in [("unversioned", None), ("legacy", mcp_server.PROTOCOL_VERSION)]:
            marker.reset_mock()
            reply, data = post(legacy + [last], version)
            check("T173 bounded refusal " + label, reply.status == 400 and data["error"]["code"] == -32600 and
                  "at most %d messages" % limit in data["error"]["message"] and
                  all(reply.headers.get(k) == v for k, v in entry._CORS.items()))
            check("T173 no scan or execution " + label,
                  not marker.called and not limiter.keys and not assess.await_count and not records)
            check("T173 response version " + label, reply.headers.get("mcp-protocol-version") == version)
        reply, data = post(legacy)
        check("T173 scan spy sees a bounded batch", marker.call_count == limit)
        check("T173 batch at the cap still works", reply.status == 200 and
              len(data) == assess.await_count == len(limiter.keys) == len(records) == limit and
              all("result" in item for item in data))


def test_f4_protocol_context_restored_even_on_nested_or_failed_requests():
    import json
    from unittest.mock import AsyncMock, patch

    worker = entry.Default()
    worker.env = types.SimpleNamespace(CALL_LIMITER=_Limiter(10))
    rows = []
    version = "2026-07-28"
    label = "not-a-public-family"
    prefix = "io.modelcontextprotocol/"
    private = {prefix + "protocolVersion": version, prefix + "clientCapabilities": {},
               prefix + "clientInfo": {"name": label, "version": label}}
    headers = {"McP-MeThOd": "tools/list", "MCP-Protocol-Version": version, "x-mcp-client": label}
    listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": private}}
    call = _call(ADDRESS)
    initial = {"jsonrpc": "2.0", "id": 7, "method": "initialize",
               "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": label, "version": label}}}

    async def post(body, fields):
        request = FakeRequest("https://example.invalid/mcp", "POST", {"cf-connecting-ip": "test", **fields})
        request.json = AsyncMock(return_value=body)
        return await worker.fetch(request)

    async def nested(*args, **kwargs):
        check("F4 outer client is isolated before engine", mcp_server.declared_client() == "")
        token = mcp_server._LAST_CLIENT_INFO.set("outer")
        try:
            response = await post(initial, {})
            check("F4 nested initialize restores its parent context",
                  response.status == 200 and mcp_server.declared_client() == "outer")
        finally:
            mcp_server._LAST_CLIENT_INFO.reset(token)
        return {"risk_level": "low"}

    async def exercise():
        token = mcp_server._LAST_CLIENT_INFO.set("caller")
        try:
            response = await post(listing, headers)
            check("F4 modern list accepts mixed-case header fields",
                  response.status == 200 and mcp_server.declared_client() == "caller" and
                  response.headers.get("mcp-protocol-version") == version and
                  json.loads(response.body).get("result", {}).get("resultType") == "complete" and
                  rows == [(["tools/list", "", "", "", "??", ""], [1.0, 0.0])])
            before = len(rows)
            for fields, message in [
                    ({**headers, "McP-MeThOd": "Tools/List"}, listing),
                    ({**headers, "mcp-method": "tools/list"}, listing),
                    (headers, {**listing, "params": {"_meta": {**private, prefix + "clientCapabilities": label}}})]:
                response = await post(message, fields)
                check("F4 invalid routing is private and inert", response.status == 400 and
                      label not in (response.body or "") and label not in repr(response.headers) and
                      len(rows) == before and mcp_server.declared_client() == "caller")
            response = await post(call, {"user-agent": "curl/8.0"})
            check("F4 classic call after nested initialization is independently attributed",
                  response.status == 200 and json.loads(response.body).get("result", {}).get("structuredContent") ==
                  {"risk_level": "low"} and mcp_server.declared_client() == "caller" and rows[-2:] == [
                      (["initialize", "", "", "", "??", ""], [1.0, 0.0]),
                      (["tools/call", "assess_token_risk", "low", "curl", "??", ""], [1.0, 0.0])])
            check("F4 no private label or address in bounded events", label not in repr(rows) and
                  ADDRESS not in repr(rows))
            request = FakeRequest("https://example.invalid/mcp", "POST", headers)

            async def broken():
                mcp_server._LAST_CLIENT_INFO.set(label)
                raise ValueError(label)

            request.json = broken
            response = await worker.fetch(request)
            check("F4 failed parse restores context without raw errors", response.status == 400 and
                  json.loads(response.body) == {"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}}
                  and label not in repr(response.headers) and mcp_server.declared_client() == "caller")
        finally:
            mcp_server._LAST_CLIENT_INFO.reset(token)

    with patch.object(risk, "assess", nested), \
            patch.object(entry, "_record", lambda env, blobs, doubles: rows.append((blobs, doubles))):
        asyncio.run(exercise())


def test_f4_public_metadata_is_visible_to_browser_clients():
    from unittest.mock import AsyncMock, patch

    classic, modern = "2025-06-18", "2026-07-28"
    retry = str(entry.RATE_LIMIT_PERIOD_SECONDS)
    exposure = "access-control-expose-headers"
    protocol = "mcp-protocol-version"

    def verify(label, reply, code, version, delay):
        declarations = [v for k, v in reply.headers.items() if k.lower() == exposure]
        names = [v.strip().lower() for line in declarations for v in line.split(",")]
        check("F4 transport status and public values " + label, reply.status == code and
              reply.headers.get(protocol) == version and reply.headers.get("retry-after") == delay)
        check("F4 exposes only protocol and delay " + label, len(declarations) == 1 and
              sorted(names) == [protocol, "retry-after"] and
              all(k.lower() != "access-control-allow-credentials" for k in reply.headers))

    with patch.object(risk, "assess", AsyncMock(return_value={"risk_level": "unknown"})), \
            patch.object(entry, "_record"):
        for label, method, version, denied in [
                ("classic", "tools/call", classic, False), ("discover", "server/discover", modern, False),
                ("list", "tools/list", modern, False), ("modern", "tools/call", modern, False),
                ("classic denied", "tools/call", classic, True), ("modern denied", "tools/call", modern, True),
                ("HTTP denied", "http", None, True)]:
            worker = entry.Default()
            worker.env = types.SimpleNamespace(CALL_LIMITER=_Limiter(0 if denied else 1))
            fields = {"origin": "https://app.example", "cf-connecting-ip": "fixture", exposure: "private-field"}
            if version:
                fields[protocol] = version
            message = _call(ADDRESS) if method == "tools/call" else {
                "jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
            if version == modern:
                fields["mcp-method"] = method
                if method == "tools/call":
                    fields["mcp-name"] = message["params"]["name"]
                message["params"]["_meta"] = {"io.modelcontextprotocol/protocolVersion": modern,
                                              "io.modelcontextprotocol/clientCapabilities": {}}
            path = "assess" if method == "http" else "mcp"
            request = FakeRequest("https://example.invalid/" + path, "POST", fields)
            request.json = AsyncMock(return_value=message)
            response = asyncio.run(worker.fetch(request))
            verify(label, response, 429 if denied else 200, version, retry if denied else None)


def test_f4_modern_tool_error_content_is_bounded():
    """Real validation happens below the protocol checks and must not reflect field values."""
    import json
    import socket
    from unittest.mock import AsyncMock, patch

    version, prefix = "2026-07-28", "io.modelcontextprotocol/"
    tools = {"assess_token_risk": "assess", "get_token_liquidity": "liquidity", "find_new_hot_pools": "new_pools"}
    risk_tool, depth_tool, pools = tools
    identity = {"name": "vetagent", "version": mcp_server.SERVER_VERSION, "title": "VetAgent"}

    async def post(tool, arguments, *, modern=True, allow=1):
        worker = entry.Default()
        limiter = _Limiter(allow)
        worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)
        params = {"name": tool, "arguments": arguments}
        headers = {"user-agent": "curl/8.0", "cf-connecting-ip": "fixture"}
        if modern:
            params["_meta"] = {prefix + "protocolVersion": version, prefix + "clientCapabilities": {}}
            headers.update({"mcp-protocol-version": version, "mcp-method": "tools/call", "mcp-name": tool})
        request = FakeRequest("https://example.invalid/mcp", "POST", headers)
        request.json = AsyncMock(return_value={"id": 0, "method": "tools/call", "jsonrpc": "2.0", "params": params})
        rows = []
        with patch.object(entry, "_record", lambda env, blobs, doubles: rows.append((blobs, doubles))):
            response = await worker.fetch(request)
        return response, json.loads(response.body), rows, len(limiter.keys)

    async def exercise():
        messages = {}
        for variant in ("!opaque-input-a", "!different-input-b"):
            cases = [(risk_tool, "address", {"address": variant}, None),
                     (depth_tool, "address", {"address": variant}, None),
                     (pools, "chain", {"chain": variant}, None), (pools, "limit", {"limit": variant}, None),
                     (risk_tool, "require_requested_network",
                      {"address": ADDRESS, "require_requested_network": variant}, None),
                     (depth_tool, "market_ref", {"address": ADDRESS, "market_ref": variant}, None),
                     (pools, "min_volume_24h_usd", {"min_volume_24h_usd": variant}, None),
                     (risk_tool, "scope", {"address": ADDRESS, "chain_hint": "base", "require_requested_network": True},
                      risk.AssessmentScopeError("base", variant, variant))]
            for tool in tools:
                valid = {"chain": "base"} if tool == pools else {"address": ADDRESS}
                cases.extend([(tool, "validation", valid, ValueError(variant)),
                              (tool, "lookalike", valid, ValueError("assessment_scope_unconfirmed: " + variant)),
                              (tool, "runtime", valid, RuntimeError(variant))])
            for tool, field, args, failure in cases:
                if failure is None:
                    response, reply, rows, debits = await post(tool, args)
                else:
                    with patch.object(risk, tools[tool], AsyncMock(side_effect=failure)) as run:
                        response, reply, rows, debits = await post(tool, args)
                    check("F4E injected tool ran once " + field, run.await_count == 1)
                label = field + " " + tool
                result = reply.get("result", {})
                content = result.get("content") or [{}]
                text = content[0].get("text", "")
                check("F4E complete text error " + label, response.status == 200 and
                      response.headers.get("mcp-protocol-version") == version and
                      reply == {"jsonrpc": "2.0", "id": 0, "result": {
                          "resultType": "complete", "isError": True, "_meta": {prefix + "serverInfo": identity},
                          "content": [{"type": "text", "text": text}]}} and isinstance(text, str) and bool(text.strip()))
                doubles = [1.0, 1.0]
                if tool == risk_tool:
                    doubles.append({"address": 104.0, "require_requested_network": 106.0, "scope": 109.0,
                                    "validation": 110.0, "lookalike": 110.0, "runtime": 111.0}[field])
                check("F4E single bounded tool event " + label, debits == 1 and
                      rows == [(["tools/call", tool, "", "curl", "??", ""], doubles)])
                check("F4E no caller text " + label, variant not in repr((reply, response.headers, rows)).lower())
                check("F4E stable explanation " + label, text == messages.setdefault((tool, field), text))
                check("F4E typed scope only " + label,
                      ("assessment_scope_unconfirmed" in text) == (field == "scope"))
                if failure is None:
                    check("F4E names the field " + label, field in text.lower())
                if field == "runtime":
                    check("F4E distinguishes execution from input " + tool,
                          "failed" in text.lower() and text != messages[tool, "validation"])
                if field in ("validation", "lookalike"):
                    check("F4E invalid input remains actionable " + label, "invalid" in text.lower())

        with patch.object(risk, "assess", AsyncMock(return_value={"risk_level": "medium"})) as assess:
            response, reply, rows, debits = await post(risk_tool, [])
            check("F4E invalid protocol arguments never run", response.status == 400 and
                  reply.get("error", {}).get("code") == -32602 and "result" not in reply and not rows and not debits)
            response, reply, rows, debits = await post(risk_tool, {"address": ADDRESS}, allow=0)
            check("F4E denied call stays a rate error", response.status == 429 and
                  reply.get("error", {}).get("code") == -32000 and "result" not in reply and
                  len(rows) == debits == 1 and rows[0][1] == [1.0, 1.0, 112.0] and not assess.await_count)
            for modern in (False, True):
                response, reply, rows, debits = await post(risk_tool, {"address": ADDRESS}, modern=modern)
                result = reply.get("result", {})
                check("F4E useful tool data survives", response.status == 200 and
                      result.get("structuredContent") == {"risk_level": "medium"} and
                      (result.get("resultType") == "complete") == modern and not result.get("isError") and
                      len(rows) == debits == 1 and rows[0][1] == [1.0, 0.0])
        with patch.object(risk, "assess", AsyncMock(side_effect=ValueError("Check this network."))):
            response, reply, _, _ = await post(risk_tool, {"address": ADDRESS}, modern=False)
            check("F4E classic tool error keeps its established shape", response.status == 200 and
                  reply.get("result") == {"isError": True, "content": [{"type": "text", "text": "Check this network."}]})

    async def offline():
        with (patch.object(risk, "_fetch_json", side_effect=AssertionError) as fetch,
              patch.object(socket, "getaddrinfo", side_effect=AssertionError) as resolve,
              patch.object(socket.socket, "connect", side_effect=AssertionError) as connect):
            await exercise()
            check("F4E validation never reaches a provider",
                  not fetch.called and not resolve.called and not connect.called)

    asyncio.run(offline())


def _f21_request(args, modern=False):
    method, tool = "tools/call", "assess_token_risk"
    meta = {"failure": 112, "reason": "opaque-marker"}
    headers = {"user-agent": "curl/8.0", "cf-connecting-ip": "fixture"}
    if modern:
        meta.update({mcp_server.PROTOCOL_META: mcp_server.MODERN_PROTOCOL, mcp_server.CAPABILITIES_META: {}})
        headers.update({"mcp-protocol-version": mcp_server.MODERN_PROTOCOL, "mcp-method": method, "mcp-name": tool})
    params = {"name": tool, "_meta": meta}
    if args is not Ellipsis:
        params["arguments"] = args
    return _usage_request(_usage_message(method, params), headers=headers)


_F36_MISSING = ("Invalid token address. params.arguments.address is missing or blank. "
                "From discovery, pass assessment_args unchanged as the entire arguments object when present. "
                "Otherwise ask for a verified contract or mint. Never guess an address or chain.")
_F36_MALFORMED = ("Invalid token address. For params.arguments.address, use a verified EVM token contract "
                  "(0x + 40 hex digits) or case-sensitive Solana mint (32-44 base58 characters). "
                  "Avoid symbols, URLs, pool IDs and chain prefixes.")


def test_f21_recorded_assessment_failures():
    """Check the validator actually reached, before any provider work, across both transports."""
    import json
    from unittest.mock import patch

    address = "0x" + "1" * 40
    marker = "opaque-marker"
    generic = "Invalid tool arguments. Check the tool's input schema."
    bad_address = "Invalid address. Use an EVM or Solana token address."
    bad_string = "address must be a token address string."
    bad_flag = "require_requested_network must be a boolean."
    bad_hint = "chain_hint must be a network name string."
    bad_network = "require_requested_network needs an explicit supported chain_hint."
    missing_hint = "reference_pool_id requires an explicit supported chain_hint."
    pool = {"address": address, "reference_pool_id": None, "chain_hint": "base"}
    selector = ("Assessment cannot select a pool. Use reference_pool_id with chain_hint and "
                "require_requested_network=true to compare venues, or get_token_liquidity "
                "to look up a specific market.")
    invalid = "Invalid token address: %r (EVM needs 0x + 40 hex chars, Solana needs base58 32-44 chars)"
    cases = [
        (Ellipsis, 102, _F36_MISSING, _F36_MISSING),
        ({}, 102, _F36_MISSING, _F36_MISSING),
        ({"address": " \t "}, 102, _F36_MISSING, _F36_MISSING),
        ({"address": None, "require_requested_network": 1}, 103, bad_string, bad_string),
        ({"address": []}, 103, bad_string, bad_string),
        ({"address": marker}, 104, _F36_MALFORMED, _F36_MALFORMED),
        ({"address": "?" + marker}, 104, _F36_MALFORMED, _F36_MALFORMED),
        ({"chain_hint": 1}, 105, bad_hint, bad_hint),
        ({"chain_hint": "base", "chain": "eth"}, 105, "Conflicting assessment network values.", generic),
        ({"require_requested_network": True, "chain_hint": marker}, 105, bad_network, bad_network),
        ({"require_requested_network": 1, "chain_hint": []}, 106, bad_flag, bad_flag),
        ({"market_ref.pool_id": marker, "address": None}, 107, selector, generic),
        ({"reference_pool_id": marker, "chain_hint": [], "pool": None}, 108, missing_hint, missing_hint),
        (pool, 108, "reference_pool_id requires require_requested_network=true.", generic),
        ({**pool, "require_requested_network": True}, 108,
         "reference_pool_id must be a complete pool ID on the requested network.", generic),
    ]
    scope = risk.AssessmentScopeError("base", None, marker)
    injected = [
        (scope, 109, "assessment_scope_unconfirmed: " + str(scope),
         "assessment_scope_unconfirmed: The requested network could not be confirmed."),
        (ValueError(bad_flag), 110, bad_flag, bad_flag),
        (ValueError(invalid % marker), 110, invalid % marker, bad_address),
        (ValueError(marker), 110, marker, generic),
        (RuntimeError(bad_flag), 111, "Tool execution failed: " + bad_flag, "Tool execution failed."),
    ]
    worker, limiter, points = entry.Default(), _Limiter(1000), []
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter, ANALYTICS=types.SimpleNamespace(writeDataPoint=points.append))
    js = types.SimpleNamespace(Object=types.SimpleNamespace(fromEntries=dict))
    ffi = types.SimpleNamespace(to_js=lambda obj, dict_converter: dict_converter(obj))

    async def pair(index, args, code, classic, modern):
        before = len(limiter.keys)
        points.clear()
        replies = [await worker.fetch(_f21_request(args, mode)) for mode in (False, True)]
        label = "F21 case %d" % index
        blobs, doubles = _risk_failure(code)
        point = {"blobs": blobs, "doubles": doubles, "indexes": ["tools/call"]}
        check(label + " complete rows", points == [point, point] and
              all(type(p["doubles"][2]) is float for p in points))
        check(label + " attribution and debit", len(limiter.keys) == before + 2
              and marker not in repr(points) and address not in repr(points))
        for mode, (reply, text) in enumerate(zip(replies, (classic, modern))):
            result = {"isError": True, "content": [{"type": "text", "text": text}]}
            if mode:
                result.update(resultType="complete", _meta={"io.modelcontextprotocol/serverInfo": {
                    "name": "vetagent", "version": mcp_server.SERVER_VERSION, "title": "VetAgent"}})
            expected = {"jsonrpc": "2.0", "id": 7, "result": result}
            check(label + " response bytes %d" % mode, reply.status == 200 and reply.body == json.dumps(expected)
                  and reply.headers.get("x-vetagent-ratelimit") == "ok")

    async def exercise():
        for index, case in enumerate(cases):
            await pair(index, *case)
        for index, (exception, *expected) in enumerate(injected, len(cases)):
            with patch.object(risk, "assess", side_effect=exception) as run:
                await pair(index, {"address": address, "chain_hint": "base", "require_requested_network": True},
                           *expected)
                check("F21 injected failure reached", run.await_count == 2)

        # Hold two finished replies across a scheduling boundary before either is recorded.
        original, timeline = mcp_server._call_tool, []

        async def overlap(*args, **kwargs):
            reply = await original(*args, **kwargs)
            timeline.append("ready")
            await asyncio.sleep(0)
            timeline.append("return")
            return reply

        points.clear()
        with patch.object(mcp_server, "_call_tool", overlap):
            await asyncio.gather(worker.fetch(_f21_request({"address": None})), worker.fetch(_f21_request({}, True)))
        check("F21 overlapping response provenance", timeline == ["ready", "ready", "return", "return"] and
              points == [{"blobs": b, "doubles": d, "indexes": b[:1]} for b, d in
                         (_risk_failure(103), _risk_failure(102))])

    with (patch.dict(sys.modules, {"js": js, "pyodide.ffi": ffi}), patch.dict(risk._ONCHAIN),
          patch.object(risk, "_fetch_json", side_effect=AssertionError) as upstream):
        asyncio.run(exercise())
        check("F21 never reaches a provider", not upstream.called)


def test_f36_address_corrections_neither_adopt_nor_echo_input():
    import json
    from unittest.mock import patch

    marker = "opaque-marker"
    token = "0x" + "aB" * 20
    flat = {"address": token, "chain_hint": "base", "require_requested_network": True}
    missing = [{"address": ""}, {"token_address": token}, {"assessment_args": flat}, {"arguments": flat},
               {marker: flat, "address": "\n\t"}]
    malformed = [{"address": value, marker: flat} for value in (
        "SYNTH", token[:-1], "0xabc...", "base_" + token, "0x" + "12" * 32,
        "https://example.invalid/" + marker + "?token=" + token, token + "\u200b", "?" + marker)]
    worker, limiter, rows = entry.Default(), _Limiter(1000), []
    worker.env = types.SimpleNamespace(CALL_LIMITER=limiter)

    async def exercise():
        for modern in (False, True):
            for args_list, code, text in ((missing, 102, _F36_MISSING), (malformed, 104, _F36_MALFORMED)):
                for index, args in enumerate(args_list):
                    rows.clear()
                    before = len(limiter.keys)
                    reply = await worker.fetch(_f21_request(args, modern))
                    result = json.loads(reply.body).get("result", {})
                    check("F36 correction %s %d %d" % (modern, code, index),
                          reply.status == 200 and result.get("isError") is True and "structuredContent" not in result
                          and result.get("content") == [{"type": "text", "text": text}]
                          and (result.get("resultType") == "complete") == modern
                          and rows == [_risk_failure(code)] and len(limiter.keys) == before + 1
                          and marker not in repr((reply.body, reply.headers)) and token not in reply.body)

    with (patch.object(entry, "_record", lambda env, blobs, doubles: rows.append((blobs, doubles))),
          patch.dict(risk._ONCHAIN), patch.object(risk, "_fetch_json", side_effect=AssertionError) as fetch,
          patch.object(risk, "cf_fetch", side_effect=AssertionError) as rpc,
          patch.object(risk, "_cache_get", side_effect=AssertionError) as cache,
          patch.object(risk, "_owner_powers", side_effect=AssertionError) as owner):
        asyncio.run(exercise())
        check("F36 invalid assessments do no provider or cache work",
              not any(mock.called for mock in (fetch, rpc, cache, owner)))


def test_f21_batch_attribution_and_sink_failure():
    import json
    from unittest.mock import patch

    method, tool = "tools/call", "assess_token_risk"
    headers = {"user-agent": "curl/8.0", "cf-connecting-ip": "fixture"}
    dispatch = mcp_server._call_tool

    async def injected(req_id, params, **kwargs):
        if req_id == 2:
            raise RuntimeError("opaque-marker")
        if req_id == 3:
            return {"jsonrpc": "2.0", "id": 3, "failure": 109, "code": 103,
                    "result": {"isError": True, "reason": 112, "structuredContent": {"failure": 106}}}
        if req_id == 4:
            # A matching RPC code in a plain mapping does not establish a limiter refusal.
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "opaque-marker"}}
        return await dispatch(req_id, params, **kwargs)

    batch = [_call(i=i, address="synthetic") for i in range(1, 11)]
    batch[0]["params"]["arguments"] = None
    del batch[4]["id"]
    batch[5]["id"] = False
    batch[6]["params"] = {"name": "get_token_liquidity", "arguments": {"market_ref": []}}
    batch[7]["params"]["arguments"] = {"address": None}
    expected = [
        _risk_failure(101), _risk_failure(113), _risk_failure(199), _risk_failure(199),
        _usage_row(method), _usage_row(method, error=True), _usage_row(method, "get_token_liquidity", error=True),
        _risk_failure(103), _usage_row(method, tool, "unknown", why="unstated"), _risk_failure(112)]
    requests = [_usage_request(batch[1], headers=headers), _usage_request(batch, headers=headers),
                _f21_request([], True), _usage_request(path="/assess/synthetic", headers=headers)]
    with patch.object(mcp_server, "_call_tool", injected):
        for sink in ("write", "refuse", "absent"):
            limiter = _Limiter(allow=10)
            with patch.object(entry, "_EDGE_COUNTER", limiter):
                rows, replies = _usage_capture(requests, outcome={"risk_level": "unknown"}, sink=sink)
            check("F21 mixed batch rows " + sink, rows == expected + [_usage_row("http", tool, error=True)])
            codes = [json.loads(replies[i][2]).get("error", {}).get("code") for i in (0, 2)]
            wire = json.loads(replies[1][2])
            check("F21 unrecorded single failures and batch delivery " + sink,
                  [r[0] for r in replies] == [200, 200, 400, 429] and codes == [-32603, -32602]
                  and len(limiter.keys) == 12 and [item["id"] for item in wire] == [1, 2, 3, 4, None, 7, 8, 9, 10]
                  and wire[1]["error"] == {"code": -32603, "message": "Internal error"})
            if sink == "write":
                delivered = replies
            else:
                check("F21 unavailable sink preserves all replies " + sink, delivered == replies)


def test_f25_assessment_scope_on_both_transports():
    """The only listing is on Ethereum. A misplaced instruction must never reach it."""
    import json
    from unittest.mock import patch
    import test_risk as fixtures

    token, pool = "0x" + "ef" * 20, "0x" + "ab" * 20
    mint, venue = "Q" + "aB" * 21, "R" + "bC" * 21
    pair = dict(fixtures._t030_pair(reserves=False), pairAddress=pool)
    bare = dict(address=token)
    hinted = dict(bare, chain_hint="eth")
    strict = dict(hinted, require_requested_network=True)
    reference = dict(strict, reference_pool_id=pool)
    solana = dict(reference, address=mint, chain_hint="solana", reference_pool_id=venue)
    misplaced = ("Put all assessment inputs in params.arguments. Use chain_hint for the network "
                 "and require_requested_network=true to require it.")
    reads, points = [], []
    worker = entry.Default()
    worker.env = types.SimpleNamespace(CALL_LIMITER=_Limiter(1000),
                                       ANALYTICS=types.SimpleNamespace(writeDataPoint=points.append))

    async def fetch(url, *args, **options):
        reads.append("provider")
        if "/latest/dex/tokens/" in url:
            return {"pairs": [pair]}
        if "honeypot.is" in url:
            return fixtures._t092_report(pool)
        return [] if "/token-pairs/" in url else {"pairs": [], "data": []}

    async def send(args, modern, params=None, outer=None):
        request = _f21_request(args, modern)
        body = await request.json()
        body["params"]["_meta"].update(progressToken=7, extension={"pair_id": "opaque"})
        body["params"].update(params or {})
        body.update(outer or {})
        reads.clear()
        points.clear()
        owner.reset_mock()
        reply = await worker.fetch(request)
        wire = json.loads(reply.body)
        result = wire.get("result", {})
        ordinary = wire == {"jsonrpc": "2.0", "id": 7, "result": result}
        return reply.status, result if ordinary else {}

    def recorded(row):
        blobs, doubles = row
        return points == [{"blobs": blobs, "doubles": doubles, "indexes": blobs[:1]}]

    async def refuse(label, args, modern, code, **fields):
        status, result = await send(args, modern, **fields)
        text = result.get("content", [{}])[0].get("text", "")
        expected = {"isError": True, "content": [{"type": "text", "text": text}]}
        if modern:
            expected.update(resultType="complete", _meta={"io.modelcontextprotocol/serverInfo": {
                "name": "vetagent", "version": mcp_server.SERVER_VERSION, "title": "VetAgent"}})
        check("F25 " + label + (" modern" if modern else " classic"),
              status == 200 and result == expected and recorded(_risk_failure(code))
              and not reads and not owner.called and bool(text) and (code != 114 or text == misplaced)
              and not any(s in text for s in ("0x", mint, venue, "opaque", str(code))))

    async def exercise(modern):
        for i, extra in enumerate(({}, {"chain_hint": ""}, {"chain_hint": None}, {"chain_hint": " \t"},
                                   {"require_requested_network": True},
                                   {"chain_hint": "", "require_requested_network": True},
                                   {"chain_hint": None, "require_requested_network": True})):
            await refuse("spelling lone %d" % i, dict(bare, chain="bnb", **extra), modern, 114)
        await refuse("spelling unknown", dict(bare, chain="opaque"), modern, 114)
        for i, args in enumerate((dict(hinted, chain="bsc"), dict(hinted, chain=None), dict(hinted, chain=" "),
                                  dict(hinted, chain="eth", chain_hint=1),
                                  dict(bare, chain="opaque", chain_hint="opaque"))):
            await refuse("spelling invalid %d" % i, args, modern, 105)
        await refuse("control reference first", dict(reference, chain="eth", chain_hint=" "), modern, 108)

        for where in ("params", "outer"):
            cases = [
                (bare, {"address": pool}), ({}, bare), (hinted, {"address": token + " "}),
                (bare, {"chain": "bsc"}), (bare, {"chain_hint": "eth"}), (hinted, {"chain": "bsc"}),
                (strict, {"chain_hint": "bsc"}), (hinted, {"chain_hint": []}),
                (dict(bare, chain_hint="opaque"), {"chain_hint": "opaque"}),
                (hinted, {"require_requested_network": True}), (strict, {"require_requested_network": False}),
                (strict, {"reference_pool_id": pool}), (strict, {"reference_pool_id": None}),
                (reference, {"reference_pool_id": pool[:-1]}), (reference, {"reference_pool_id": token}),
                (solana, {"address": mint.swapcase()}), (solana, {"reference_pool_id": venue.swapcase()}),
            ]
            for i, (args, fields) in enumerate(cases):
                await refuse("subject %s %d" % (where, i), args, modern, 114, **{where: fields})
            for i, (args, value) in enumerate(((bare, 0), (strict, 1), (strict, "true"))):
                await refuse("subject %s bool %d" % (where, i), args, modern, 106,
                             **{where: {"require_requested_network": value}})
            for key in ("market_ref", "pair_id", "market-ref[pool_id]"):
                await refuse("selector " + where + " " + key, strict, modern, 107, **{where: {key: "opaque"}})

        await refuse("subject mixed", strict, modern, 114, params={"chain": "eth"}, outer={"chain": "bsc"})
        await refuse("subject legacy strict", dict(strict, chain_hint=" ", chain="eth"), modern, 114,
                     outer={"require_requested_network": False})
        for size in (20, 32):
            ref = "0x" + "ab" * size
            args = dict(reference, chain="mainnet", reference_pool_id=ref, extension={"chain": "opaque"})
            repeat = dict(address=token.upper(), chain_hint=" ERC20 ", chain="ethereum",
                          require_requested_network=True, reference_pool_id=ref.upper())
            status, result = await send(args, modern, dict(repeat, progressToken=7), repeat)
            answer = result.get("structuredContent", {})
            check("F25 control corrected reference %d %s" % (size, modern),
                  status == 200 and reads and answer.get("risk_level") == "low"
                  and answer.get("evidence", {}).get("reference_pool", {}).get("pool_id") == ref
                  and recorded(_usage_row("tools/call", "assess_token_risk", "low")))

        status, result = await send(dict(bare, chain_hint="bnb"), modern,
                                    {"require_requested_network": False, "tag": {"market_ref": None}},
                                    {"chain": "bsc", "_meta": {"chain": "eth"}})
        answer = result.get("structuredContent", {})
        check("F25 control soft fallback %s" % modern,
              status == 200 and reads and answer.get("risk_level") == "low"
              and answer.get("network_selection", {}).get("status") == "different"
              and answer.get("evidence", {}).get("chain_searched") == "ethereum"
              and recorded(_usage_row("tools/call", "assess_token_risk", "low")))
        for i, args in enumerate((dict(strict, chain_hint="bnb"), dict(strict, chain_hint=" \t", chain="bnb"))):
            status, result = await send(args, modern)
            check("F25 control strict %d %s" % (i, modern),
                  status == 200 and reads and result.get("isError") is True and "structuredContent" not in result
                  and "assessment_scope_unconfirmed" in str(result) and recorded(_risk_failure(109)))
        with patch.object(risk, "assess", side_effect=ValueError(misplaced)):
            await refuse("control text alone cannot assign a reason", bare, modern, 110)
        with patch.object(risk, "assess", return_value={"risk_level": "medium"}):
            status, result = await send(solana, modern, solana, solana)
            check("F25 control equal Solana strings %s" % modern, status == 200
                  and result.get("structuredContent") == {"risk_level": "medium"}
                  and recorded(_usage_row("tools/call", "assess_token_risk", "medium")))

    js = types.SimpleNamespace(Object=types.SimpleNamespace(fromEntries=dict))
    ffi = types.SimpleNamespace(to_js=lambda obj, dict_converter: dict_converter(obj))
    with (patch.dict(sys.modules, {"js": js, "pyodide.ffi": ffi}), patch.dict(risk._ONCHAIN),
          patch.object(risk, "_fetch_json", fetch), patch.object(risk, "_owner_powers", return_value=None) as owner):
        for mode in (False, True):
            asyncio.run(exercise(mode))


def test_f25_reason_provenance_and_batch_recovery():
    import json
    from unittest.mock import patch

    args = {"address": "0x" + "ef" * 20, "chain_hint": "eth"}
    tool = "assess_token_risk"
    for code, expected in ((114, 114), (115, 199), (114.0, 199), (None, 199)):
        async def dispatch(req_id, params, **kwargs):
            reply = {"jsonrpc": "2.0", "id": req_id, "reason": 114, "result": {"isError": True, "failure": 114}}
            return reply if code is None else mcp_server._CallFailure(reply, code)

        with patch.object(mcp_server, "_call_tool", dispatch):
            rows, _ = _usage_capture([_f21_request(args, mode) for mode in (False, True)])
            check("F25 bound private reason %r" % code, rows == [_risk_failure(expected)] * 2)

    batch = [_usage_message("tools/call", {"name": tool, "arguments": args}) | {"id": i} for i in range(5)]
    batch[0]["chain"] = "bsc"
    del batch[1]["id"]
    batch[1]["address"] = "opaque"
    batch[2]["params"]["name"] = "find_new_hot_pools"
    batch[2]["params"]["chain"] = "bsc"
    batch[3]["params"]["require_requested_network"] = True
    rows, replies = _usage_capture([_usage_request(batch)])
    wire = json.loads(replies[0][2])
    check("F25 batch isolates notifications, discovery and corrected calls",
          rows == [_risk_failure(114), _usage_row("tools/call"),
                   _usage_row("tools/call", "find_new_hot_pools", "partial"),
                   _risk_failure(114), _usage_row("tools/call", tool, "medium")]
          and replies[0][0] == 200 and [item["id"] for item in wire] == [0, 2, 3, 4]
          and [item["result"].get("isError", False) for item in wire] == [True, False, True, False])


def test_stale_empty_market_cannot_confirm_no_trace():
    """W58. A failed refresh cannot turn a missing sell record into a no-trace finding."""
    import json
    import socket
    from unittest.mock import patch
    from test_mcp import _t118_market_cache

    address, pool = _T115_TOKEN, _T115_POOL
    dex = "https://api.dexscreener.com/latest/dex/tokens/" + address
    gt = "https://api.geckoterminal.com/api/v2/networks/base/tokens/" + address + "/pools"
    sell = "https://api.honeypot.is/v2/IsHoneypot?address=" + address + "&chainID=8453"
    providers = {dex: "dexscreener", gt: "geckoterminal"}
    listed = dict(id="base_" + pool, attributes=dict(address=pool, base_token_price_usd="1",
                  reserve_in_usd="95000", transactions=dict(h24=dict(buys=10, sells=3))),
                  relationships=dict(base_token=dict(data=dict(id="base_" + address)),
                                     quote_token=dict(data=dict(id="base_" + _T115_QUOTE))))
    danger = dict(simulationSuccess=True, simulationResult=dict(buyTax=0, sellTax=100),
                  honeypotResult=dict(isHoneypot=True))

    async def assess(failed, *, age=120, nullable=False, fallback=None, simulator=None, mcp=False):
        # The cache adapter stores serialized replies. The engine still decides when
        # to read, refresh and reuse each one, and the real writer emits the point.
        now = 1800000000
        empty = {dex: {"pairs": None if nullable else []}, gt: {"data": []}}
        cache = {} if age is None else {url: (now - age, data) for url, data in empty.items()}
        routes = {dex: (200, empty[dex]), gt: fallback or (200, empty[gt]), sell: simulator or (404, {})}
        routes.update({url: (429, {}) for url in failed})
        request = (_f21_request(dict(address=address, chain_hint="base", verbose=True), modern=True)
                   if mcp else _usage_request(path="/assess/" + address + "?chain=base"))
        points = []
        worker = entry.Default()
        worker.env = types.SimpleNamespace(ANALYTICS=types.SimpleNamespace(writeDataPoint=points.append))
        with (_t118_market_cache([now], cache, routes, reader=risk._fetch_json) as (calls, _),
              patch.object(risk, "_owner_powers", return_value=None), patch.object(asyncio, "sleep") as delay,
              patch.object(socket.socket, "connect", side_effect=AssertionError) as connect,
              patch.object(socket, "getaddrinfo", side_effect=AssertionError) as resolve):
            response = await worker.fetch(request)
        reply = json.loads(response.body)
        result = reply["result"]["structuredContent"] if mcp else reply
        assert response.status == 200 and not delay.called and not connect.called and not resolve.called
        assert calls == ([sell] if age == 60 else [dex, gt, sell])
        return result, points

    def recorded(points, method, verdict, why):
        blobs, numbers = _usage_row(method, "assess_token_risk", verdict, why=why)
        return points == [{"blobs": blobs, "doubles": numbers, "indexes": [method]}]

    def retry(result):
        return (result["risk_level"] == "unknown" and result["risk_score"] == 40
                and result["confidence"] == "low" and result.get("unknown_kind") == "mixed"
                and result.get("next_action") == "retry" and result.get("retry_after_seconds") == 60)

    async def run():
        for label, failed, options in (
            ("primary", (dex,), {}),
            ("fallback", (gt,), {"mcp": True}),
            ("both", (dex, gt), {"age": 900}),
            ("nullable and live fallback 404", (dex,), {"nullable": True, "fallback": (404, {}), "mcp": True}),
        ):
            result, points = await assess(failed, **options)
            ev = result["evidence"]
            gaps = ev["data_gaps"]
            tag = "F26 " + label + " "
            check(tag + "keeps the 404 and attributes each failed refresh once",
                  sorted(g["source"] for g in gaps if g["dimension"] == "liquidity"
                         and g["reason"].startswith("upstream request failed: refresh failed"))
                  == sorted(providers[url] for url in failed) and len(gaps) == len(failed) + 1
                  and any(g["dimension"] == "sellability" and g["source"] == "honeypot.is"
                          and "has no record" in g["reason"] for g in gaps))
            age = options.get("age", 120)
            check(tag + "discloses stale age with one warning and no current absence",
                  len(ev.get("served_stale", ())) == len(failed) and result["evidence_max_age_seconds"] == age
                  and "%d seconds old" % age in result["recommendation"]
                  and [s["severity"] for s in result["signals"] if s["category"] == "no_liquidity"] == ["warn"]
                  and all(phrase not in str(result).lower() for phrase in
                          ("no trading pair found", "no pair was found", "no source can see this token",
                           "nothing about this token can be verified")))
            check(tag + "retries the outage and records only bounded gap classes",
                  retry(result) and "retry in about a minute" in result["recommendation"].lower()
                  and recorded(points, "tools/call" if options.get("mcp") else "http", "unknown",
                               "mixed|liquidity:failed|sellability:no record"))

        for age in (None, 901):
            result, points = await assess((dex, gt), age=age)
            check("F26 unavailable at age %s keeps the cold failure" % age,
                  retry(result) and "served_stale" not in result["evidence"]
                  and recorded(points, "http", "unknown",
                               "mixed|liquidity:dexscreener 429,geckoterminal 429|sellability:no record"))
        for label, failed, options in (("fresh cache", (dex, gt), {"age": 60}),
                                       ("refreshed", (), {}), ("live 404", (), {"fallback": (404, {})})):
            result, points = await assess(failed, **options)
            check("F26 " + label + " still supports no trace",
                  result["risk_level"] == "high" and result["risk_score"] == 70
                  and "served_stale" not in result["evidence"] and "next_action" not in result
                  and recorded(points, "http", "high", "driver=no_liquidity|liquidity:no pair|sellability:no record"))
        result, points = await assess((dex,), fallback=(200, {"data": [listed]}))
        check("F26 an available market displaces the stale negative",
              result["risk_level"] == "unknown" and result["evidence"].get("liquidity_source") == "geckoterminal"
              and result.get("next_action") == "abstain" and "retry_after_seconds" not in result
              and recorded(points, "http", "unknown", "coverage|sellability:no record"))
        result, points = await assess((gt,), simulator=(200, danger))
        check("F26 a separate fatal finding survives without a false liquidity claim",
              result["risk_level"] == "high" and result["risk_score"] == 100 and "next_action" not in result
              and any(s["severity"] == "fatal" and s["category"] == "honeypot" for s in result["signals"])
              and recorded(points, "http", "high", "driver=honeypot|liquidity:failed"))
        clean = dict(simulationSuccess=True, simulationResult=dict(buyTax=0, sellTax=0),
                     honeypotResult=dict(isHoneypot=False))
        result, points = await assess((dex,), simulator=(200, clean))
        check("F26 a clean sell cannot replace the missing market check",
              result["risk_level"] == "unknown" and result.get("unknown_kind") == "infrastructure"
              and result.get("next_action") == "retry" and result.get("retry_after_seconds") == 60
              and recorded(points, "http", "unknown", "infrastructure|liquidity:failed"))
        result, points = await assess((gt,), simulator=(429, {}))
        check("F26 two failed services have no token-side finding",
              result["risk_level"] == "unknown" and result["risk_score"] == 24
              and result.get("unknown_kind") == "infrastructure"
              and result.get("next_action") == "retry" and result.get("retry_after_seconds") == 60
              and recorded(points, "http", "unknown", "infrastructure|liquidity:failed|sellability:honeypot.is 429"))

    asyncio.run(run())


def test_usage_disclosures_reach_each_public_reader():
    """A usage label does not describe provider traffic, cache contents or browser storage."""
    import json
    from html import unescape

    worker = entry.Default()
    summary = ("New usage records exclude token and pool addresses. VetAgent may send these "
               "identifiers to data providers and cache them temporarily with the results.")
    policy = "https://vetagent.dev/privacy"

    def text(markup):
        return " ".join(unescape(re.sub(r"<[^>]+>", "", markup)).split())

    def section(page, heading):
        return page.partition("<h2>" + heading + "</h2>")[2].split("<h2>", 1)[0].split("<footer>", 1)[0]

    def get(path):
        response = asyncio.run(worker.fetch(_usage_request(path=path)))
        check("F27 " + path + " serves the document", response.status == 200 and response.body)
        return response.body

    def qualified(label, body):
        check("F27 " + label + " avoids blanket logging and deletion claims", not re.search(
            r"discarded with the response|then discarded|aggregate counts only|never an ip|"
            r"records no (addresses|identities)|no tracking|holds none|expires after 70|"
            r"out of urls and logs|not logged|no auth, no state|stores no addresses|"
            r"nothing that identifies a person|most of the traffic is crawlers", " ".join(body.lower().split())))

    privacy = get("/privacy")
    qualified("privacy", text(privacy))
    usage = text(section(privacy, "What we collect"))
    check("F27 exclusions concern new usage records and fixed categories",
          "New usage records exclude token and pool addresses, raw IP addresses and raw client strings." in usage
          and "fixed categories for the method, tool, outcome and error status" in usage
          and "For some MCP risk assessment errors, we also record the type of error." in usage)
    check("F27 optional client and verdict details have bounded scope",
          "When available, we include a country code from Cloudflare" in usage
          and "request headers, the client's declaration or the page the request came from" in usage
          and "For unknown or high verdicts, we may record which checks lacked evidence." in usage
          and "For high verdicts, we may also record the main risk signal." in usage)
    cache = text(section(privacy, "Temporary storage for repeat lookups"))
    check("F27 shared cache keys and replies can contain addresses",
          "may send token or pool identifiers to the providers listed below" in cache
          and "anyone requesting the same data can reuse the result" in cache
          and "Both the cache key and the saved reply can contain addresses." in cache)
    check("F27 reuse limits do not promise deletion", all(term in cache for term in (
          "normally reuse data for up to one minute", "If a refresh fails, we may use a reply up to 15 minutes old.",
          "reuse contract code for up to 24 hours", "These limits govern reuse. Actual storage time can vary.")))
    urls = text(section(privacy, "Addresses in URLs"))
    check("F27 GET history and POST body guidance preserve the provider caveat", all(term in urls for term in (
          "GET /assess/<address>", "GET /liquidity/<address>",
          "Optional pool identifiers", "may save URLs in history or logs",
          "send them in the body of POST /mcp or, for risk checks, POST /assess.",
          "Provider lookups and caching still apply.")))
    hosting = text(section(privacy, "Hosting and rate limits"))
    check("F27 host processing and counter lifetime are separate from usage records",
          all(term in hosting for term in ("IP address, the time and the URL", "logs are separate from our usage records",
              "hash of the connecting IP address", "ask the cache to keep each counter for 70 seconds",
              "actual deletion time can vary", "HTTP 429, retry after a minute")))
    saved = text(section(privacy, "Saved liquidity observations in your browser"))
    check("F27 local observations and comparison context stay distinct from assessment inputs",
          all(term in saved for term in ("eight compact observations", "local storage", "Only observations for the current token",
              "Clear saved observations", "does not store or log this history", "does not save its token input")))
    providers = text(section(privacy, "What reaches third parties"))
    check("F27 third parties still receive identifiers for specific checks",
          "chain and pool identifier to DexScreener" in providers
          and "pool-specific simulation also sends the selected pool address" in providers
          and "eth_getCode" in providers and "eth_call" in providers)
    contact = section(privacy, "Contact")
    check("F27 privacy retains direct and public contact links",
          'href="mailto:' in contact and 'href="https://github.com/jakegu1/vetagent"' in contact)

    landing = get("/")
    visible = landing.partition("<body>")[2].split("<footer>", 1)[0]
    qualified("homepage", text(visible))
    question = "What happens to the addresses I look up?"
    answer = (summary + " A GET lookup puts the address in the URL. "
              "Recheck liquidity also saves observations in your browser.")
    faq = section(visible, "Questions people actually ask")
    paragraph = faq.partition("<h3>" + question + "</h3>")[2].split("</p>", 1)[0]
    check("F27 visible FAQ distinguishes lookups and saved observations",
          text(paragraph) == answer + " Privacy →" and 'href="/privacy"' in paragraph)
    scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', landing, re.S)
    questions = [q for page in map(json.loads, scripts) if page.get("@type") == "FAQPage"
                 for q in page["mainEntity"]]
    qualified("structured FAQ", " ".join(q["acceptedAnswer"]["text"] for q in questions))
    check("F27 structured FAQ matches the visible answer once",
          [q["acceptedAnswer"]["text"] for q in questions if q["name"] == question]
          == [answer] and text(paragraph) == answer + " Privacy →")
    feedback = section(visible, "Using it? Tell me what you are building.")
    check("F27 feedback limits the inference from usage counts and keeps both links",
          "Usage counts alone cannot tell me whether a call came from a directory crawler or a working integration."
          in text(feedback) and 'href="mailto:' in feedback and 'href="https://github.com/jakegu1/vetagent/issues"' in feedback)

    api = get("/api")
    qualified("API", text(api))
    example = api.partition("<h3>Plain HTTP</h3>")[2].split("</pre>", 1)[0]
    check("F27 POST example discusses only the request URL",
          "POST keeps the address in the request body and out of the request URL" in example
          and "curl -X POST https://vetagent.dev/assess" in example)
    limits = section(api, "Limits")
    check("F27 API limits include storage guidance and both references",
          summary in text(limits) and "HTTP 429 with Retry-After" in text(limits)
          and 'href="/privacy"' in limits and 'href="/method"' in limits)
    for path in ("/llms.txt", "/llms-full.txt"):
        body = get(path)
        qualified(path, body)
        note = body.partition("## Privacy\n")[2].split("\n## ", 1)[0]
        check("F27 " + path + " places the GET warning in Privacy",
              " ".join(note.split()) == summary + " GET lookups include the address in the URL. See " + policy)

    with io.open(os.path.join(ROOT, "llms-install.md"), encoding="utf-8") as file:
        install = " ".join(file.read().split())
    qualified("install", install)
    check("F27 installation explains access limits and the privacy link",
          "## Access and privacy No API key or account is required. Rate limits apply. "
          + summary + " See <" + policy + ">" in install and "Email us if you want advance notice" in install)
    check("F27 installation still requires client verification and cautions against trading on unknown",
          "https://vetagent.dev/mcp" in install and "tools appear" in install
          and "must never be used to justify a trade" in install)

    version = mcp_server.MODERN_PROTOCOL
    for method in ("initialize", "server/discover"):
        params, headers = {}, {}
        if method == "server/discover":
            params["_meta"] = {mcp_server.PROTOCOL_META: version, mcp_server.CAPABILITIES_META: {}}
            headers = {"mcp-protocol-version": version, "mcp-method": method}
        request = _usage_request(_usage_message(method, params), headers=headers)
        response = asyncio.run(worker.fetch(request))
        guidance = json.loads(response.body).get("result", {}).get("instructions", "")
        qualified(method, guidance)
        check("F27 " + method + " discloses provider use and caching",
              response.status == 200 and guidance.endswith("Free, no signup. " + summary + " See " + policy))
        check("F27 " + method + " retains the decision rule and feedback path",
              guidance.startswith("Call assess_token_risk before an agent buys, holds, or recommends a token.")
              and "risk_level 'unknown' means a critical check could not run" in guidance
              and "must not be used to justify a trade" in guidance and "github.com/jakegu1/vetagent/issues" in guidance)


def main():
    print("=" * 68)
    print("HTTP telemetry: the interface the gate could not see")
    print("=" * 68)
    for _, fn in sorted((k, v) for k, v in globals().items()
                        if k.startswith("test_")):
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
