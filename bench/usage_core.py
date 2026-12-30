"""Verify a pair of fixed Analytics Engine projections without printing the report.

Use --days N for a status-only check. The private API accepts a fixed UTC
window and a callable returning (HTTP status, response bytes) for each SQL
statement. The two statements use different groupings of the same events.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import http.client
import json
import math
import os
import re
import sys


MAX_BYTES = 256 * 1024
CAP = {"control": 4, "detail": 160}
TOOLS = {"risk": "assess_token_risk", "liquidity": "get_token_liquidity", "discovery": "find_new_hot_pools"}
ROUTES = {"http": "http", "mcp": "tools/call"}
STAGES = {"server_discover": "server/discover", "handshake": "initialize", "tool_list": "tools/list"}
ALL_TOOLS = {via + "_" + k: k for via in (*ROUTES, "other") for k in TOOLS}
GAPS = {"sole", "mixed_record", "infra", "unknown_other"}
VALID = {
    "risk": {"low", "medium", "high", *GAPS},
    "liquidity": {"ok", "drained", "unpriced", "not_found", "unavailable"},
    "discovery": {"ok", "partial", "unavailable"},
}
SUMMARY = ("tools", "results", "errors", "unknowns", "sole")
STORAGE = ("legacy", "v2", "unsupported")
TOTAL = ("n", "w", "peak")


def branch(pairs, last):
    for cond, value in reversed(pairs):
        last = f"if({cond},{value},{last})"
    return last


def plan(start, end, *, today=None):
    """Build both queries from a single half-open interval of completed UTC days."""
    if today is None:
        today = datetime.now(timezone.utc).date()
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if (a.isoformat(), b.isoformat()) != (start, end) or not 1 <= (b - a).days <= 31 or b > today:
        raise ValueError("window")
    table = (
        " FROM vetagent_calls WHERE timestamp >= toDateTime('" + start + " 00:00:00') "
        "AND timestamp < toDateTime('" + end + " 00:00:00')"
    )
    own = "startsWith(blob4,'vetagent-') OR startsWith(blob4,'growth-os-')"
    legacy = "blob7 = ''"
    domain = "if(blob7 = '', 'legacy', if(blob7 = 'calls-v2-io', 'v2', 'unsupported'))"
    tool = "blob2 IN (" + ",".join("'" + name + "'" for name in TOOLS.values()) + ")"
    scope = legacy + " AND NOT (" + own + ") AND " + tool
    gap = "blob2 = 'assess_token_risk' AND blob3 = 'unknown'"
    solo = "blob6 = 'coverage|sellability:no record'"
    base = "count() AS n,sum(_sample_interval) AS w,max(_sample_interval) AS peak"
    totals = [
        f"sum(if({scope}{where},_sample_interval,0)) AS {column}"
        for column, where in zip(
            SUMMARY,
            ["", " AND blob3 != ''", " AND double2 = 1", " AND " + gap, " AND " + gap + " AND " + solo],
        )
    ]
    control = (
        "SELECT "
        + domain
        + " AS domain,"
        + base
        + ","
        + ",".join(totals)
        + table
        + " GROUP BY domain LIMIT "
        + str(CAP["control"])
        + " FORMAT JSON"
    )
    stage = branch([("blob1 = '" + name + "'", "'" + k + "'") for k, name in STAGES.items()], "'rest'")
    buckets = [("blob7 = 'calls-v2-io'", "'v2'"), ("blob7 != ''", "'unsupported'"), (own, "'self'")]
    for key, name in TOOLS.items():
        v = branch(
            [("blob1 = '" + method + "'", "'" + via + "_" + key + "'") for via, method in ROUTES.items()],
            "'other_" + key + "'",
        )
        buckets.append(("blob2 = '" + name + "'", v))
    selected = branch(buckets[3:], "'rest'")
    bucket = branch(buckets[:3], f"if({tool},{selected},if(blob2 = '',{stage},'rest'))")
    method = "blob1 IN (" + ",".join("'" + s + "'" for s in STAGES.values()) + ")"
    notcounted = (
        "blob7 != '' OR " + own + " OR (NOT (" + tool + ") AND NOT (blob2 = '' AND " + method + "))"
    )
    # Keep the expression shallow. A verdict passes only if it is one of the
    # exact literals listed here. A different word is rejected, never echoed.
    labels = ",".join("'" + v + "'" for v in sorted(set.union(*VALID.values()) - GAPS))
    why = branch(
        [
            (solo, "'sole'"),
            ("blob6 LIKE '%sellability:no record%'", "'mixed_record'"),
            ("startsWith(blob6,'infrastructure|')", "'infra'"),
        ],
        "'unknown_other'",
    )
    good = (
        "if(blob2 = '',if(blob3 = '','ok','conflict'),"
        + f"if(blob3 = 'unknown',{why},if(blob3 = '','blank',if(blob3 IN ({labels}),blob3,'conflict'))))"
    )
    outcome = (
        f"if({notcounted},'na',if(double2 = 0,{good},"
        + "if(double2 = 1 AND blob3 = '','error','conflict')))"
    )
    detail = (
        "SELECT "
        + bucket
        + " AS bucket,"
        + outcome
        + " AS outcome,"
        + base
        + table
        + " GROUP BY bucket,outcome LIMIT "
        + str(CAP["detail"])
        + " FORMAT JSON"
    )
    return {"control": control, "detail": detail}


class Invalid(ValueError):
    pass


def check(value, state="invalid"):
    if not value:
        raise Invalid(state)


def number(x):
    if isinstance(x, str):
        check(re.fullmatch(r"0|[1-9]\d{0,15}", x, re.ASCII))
        x = int(x)
    check(type(x) in (int, float) and 0 <= x <= 2**53 - 1 and math.floor(x) == x)
    return int(x)


def envelope(reply, sql, key):
    check(type(reply) is dict, "failed")
    check(
        type(reply.get("status", 200)) is int
        and reply.get("status", 200) == 200
        and reply.get("success", True) is True
        and "error" not in reply
        and reply.get("errors", []) == [],
        "failed",
    )
    check(
        {"query", "rows", "data"}
        <= reply.keys()
        <= {"query", "rows", "data", "status", "success", "errors"}
    )
    check(reply["query"] == sql)
    data = reply["data"]
    check(type(data) is list)
    check(len(data) < CAP[key], "truncated")
    check(number(reply["rows"]) == len(data), "truncated")
    return data


def measure(row, other):
    check(type(row) is dict and set(row) == set(TOTAL) | set(other))
    n, w, p = [number(row[k]) for k in TOTAL]
    check(n > 0 and 0 < p < 2**32 and n + p - 1 <= w <= n * p)
    return n, w, p


def zero():
    return {key: 0 for key in TOTAL + SUMMARY}


def read(start, end, source, *, today=None):
    """Reconcile a locally bound pair and retain only counts and fixed labels."""
    try:
        qs = plan(start, end, today=today)
        # A truncated pair may carry a failure alone, never an observation.
        if source == {"state": "truncated"}:
            return {"state": "truncated"}
        check(type(source) is dict and source.keys() == qs.keys(), "failed")
        control = envelope(source["control"], qs["control"], "control")
        detail = envelope(source["detail"], qs["detail"], "detail")
        original = {k: zero() for k in STORAGE}
        recon = {k: zero() for k in STORAGE}
        for row in control:
            n, w, p = measure(row, ["domain", *SUMMARY])
            k = row["domain"]
            check(k in STORAGE and original[k]["n"] == 0)
            nums = {v: number(row[v]) for v in SUMMARY}
            check(
                nums["sole"] <= nums["unknowns"] <= nums["results"]
                and nums["results"] + nums["errors"] <= nums["tools"] <= w
            )
            original[k].update(n=n, w=w, peak=p, **nums)
        # Rebuild all control totals independently. The method and self buckets
        # participate in the domain totals, but never in the tool counts.
        buckets = {}
        subset_n, subset_weight, selected_peak = 0, 0, 0
        for row in detail:
            n, w, p = measure(row, ["bucket", "outcome"])
            k, v = row["bucket"], row["outcome"]
            check(type(k) is str and type(v) is str)
            if k in ALL_TOOLS:
                valid = VALID[ALL_TOOLS[k]] | {"blank", "error"}
            elif k in STAGES:
                valid = {"ok", "error"}
            elif k in ("self", "rest", "v2", "unsupported"):
                valid = {"na"}
            else:
                raise Invalid("invalid")
            check(v in valid and v not in buckets.setdefault(k, {}))
            buckets[k][v] = w
            d = recon[k if k in {"v2", "unsupported"} else "legacy"]
            d["n"] += n
            d["w"] += w
            d["peak"] = max(d["peak"], p)
            if k in ALL_TOOLS:
                subset_n += n
                subset_weight += w
                selected_peak = max(selected_peak, p)
                d["tools"] += w
                if v == "error":
                    d["errors"] += w
                elif v != "blank":
                    d["results"] += w
                if v in GAPS:
                    d["unknowns"] += w
                if v == "sole":
                    d["sole"] += w
        check(recon == original, "inconsistent")
        n = sum(x["n"] for x in original.values())
        w = sum(x["w"] for x in original.values())
        check(w <= 2**53 - 1)
        d = original["legacy"]
        result = {
            "start_utc": start,
            "end_exclusive_utc": end,
            "domains": {k: x["w"] for k, x in original.items()},
            "sampled": w != n,
            "selected_sampled": subset_n != subset_weight,
        }
        if not d["n"]:
            return dict(result, state="no_legacy" if n else "empty")
        summary = dict(
            records=n,
            weight=w,
            tool_records=subset_n,
            peak_selected=selected_peak,
            tools=d["tools"],
            outcomes=d["results"],
            errors=d["errors"],
            blank=d["tools"] - d["results"] - d["errors"],
            unknowns=d["unknowns"],
            only_no_record=d["sole"],
            includes_no_record=d["sole"] + sum(entry.get("mixed_record", 0) for entry in buckets.values()),
        )
        return dict(
            result,
            state="observed",
            summary=summary,
            buckets=buckets,
            scope="Recorded legacy tool events excluding two self prefixes. Weights estimate events. "
            "Missing identities remain included. No inference of people or adoption.",
        )
    except Invalid as e:
        return {"state": str(e)}
    except (KeyError, ValueError, TypeError, OverflowError):
        return {"state": "invalid"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result)
        result[key] = value
    return result


def _exact_count(text):
    # The wire format contains counts only. Do not silently round a fraction or
    # overflow a JSON exponent on the way to the integer checks.
    value = Decimal(text)
    check(value.is_finite() and 0 <= value <= 2**53 - 1 and value == value.to_integral_value())
    return int(value)


def _bound_reply(key, sql, status, raw):
    check(type(status) is int and status == 200, "failed")
    check(type(raw) is bytes)
    check(len(raw) <= MAX_BYTES, "truncated")
    frame = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_constant=_exact_count,
        parse_float=_exact_count,
    )
    check(type(frame) is dict)
    if "meta" in frame:
        columns = ("domain", *TOTAL, *SUMMARY) if key == "control" else ("bucket", "outcome", *TOTAL)
        types = {"domain": "String", "bucket": "String", "outcome": "String", "peak": "UInt32"}
        expected = [{"name": field, "type": types.get(field, "UInt64")} for field in columns]
        check(frame.pop("meta") == expected)
    if "rows_before_limit_at_least" in frame:
        # The provider's estimate is not the number of returned groups.
        number(frame.pop("rows_before_limit_at_least"))
    if "rows_before_limit" in frame:
        check(number(frame.pop("rows_before_limit")) == number(frame["rows"]), "truncated")
    check("query" not in frame or frame["query"] == sql)
    frame["query"] = sql
    envelope(frame, sql, key)
    return frame


def measure_window(start, end, post, *, today=None):
    """Run each projection at most once. A failed read has no partial report."""
    if today is None:
        today = datetime.now(timezone.utc).date()
    source = {}
    try:
        for key, sql in plan(start, end, today=today).items():
            try:
                status, raw = post(sql)
            except Exception:
                # Transport failures can include credentials or response bodies.
                return {"state": "failed"}
            source[key] = _bound_reply(key, sql, status, raw)
    except Invalid as exc:
        return {"state": str(exc)}
    except (KeyError, ValueError, TypeError, ArithmeticError, RecursionError):
        return {"state": "invalid"}
    return read(start, end, source, today=today)


def _post(sql, account, token):
    # HTTPSConnection sends one request to this host and never follows redirects.
    conn = http.client.HTTPSConnection("api.cloudflare.com", timeout=45)
    try:
        conn.request(
            "POST",
            f"/client/v4/accounts/{account}/analytics_engine/sql",
            body=sql.encode("utf-8"),
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "text/plain",
                "Accept": "application/json",
                "x-mcp-client": "vetagent-manual-probe",
            },
        )
        response = conn.getresponse()
        check(response.status == 200, "failed")
        length = response.getheader("Content-Length")
        if length is not None:
            check(number(length) <= MAX_BYTES and response.getheader("Transfer-Encoding") is None)
        raw = response.read(MAX_BYTES + 1)
        check(length is None or len(raw) == int(length), "truncated")
        return response.status, raw
    finally:
        conn.close()


def main(argv=None):
    """Return only an exit code, including on malformed arguments or credentials."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] != "--days" or not re.fullmatch(r"[1-9]|[12][0-9]|3[01]", args[1]):
        return 2
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", account) or not re.fullmatch(r"[!-~]+", token):
        return 2

    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=int(args[1]))
    result = measure_window(
        start.isoformat(), today.isoformat(), lambda sql: _post(sql, account, token), today=today
    )
    if result["state"] not in ("observed", "empty"):
        return 1
    # The domain weights cover the whole window. Only legacy tool outcomes
    # were measured, so a mixed window is not a complete success.
    return int(bool(result["domains"]["v2"] or result["domains"]["unsupported"]))


if __name__ == "__main__":
    sys.exit(main())
