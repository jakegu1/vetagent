"""Route an existing HTTP/MCP assessment response without performing any action.

This is a limited policy example, not whole-schema validation or permission to
place an order. Scores are unused; optional caller context checks network and token identity.
"""

import argparse
import json
import re
import sys

BYTE_CAP = 1024 * 1024
_VERDICTS = ("high", "medium", "low", "unknown")
_SUPPORTED_CHAINS = ("ethereum", "bsc", "base", "polygon", "arbitrum", "optimism", "avalanche", "solana")
_EVM_ADDRESS = re.compile(r"0[xX][0-9a-fA-F]{40}")
_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_ACTIONS = {"high": ("reject", "high_risk"),
            "medium": ("manual_review", "risk_requires_review"),
            "low": ("continue_evaluation", "checks_ran_without_fatal_signal")}


def _decision(action, reason, delay=None):
    return {"action": action, "reason": reason, "retry_after_seconds": delay}


def _route(payload):
    verdict = payload.get("risk_level")
    if type(verdict) is not str or verdict not in _VERDICTS:
        return _decision("abstain", "invalid_verdict")
    if verdict != "unknown":
        action, reason = _ACTIONS[verdict]
        return _decision(action, reason)

    kind = payload.get("unknown_kind")
    if type(kind) is not str or kind not in ("coverage", "infrastructure", "mixed"):
        return _decision("abstain", "unknown_kind_unavailable")
    if kind == "coverage":
        return _decision("abstain", "coverage_requires_abstention")
    action, delay = payload.get("next_action"), payload.get("retry_after_seconds")
    if (type(action) is str and action == "retry" and type(delay) is int
            and 1 <= delay <= 2147483647):
        return _decision("retry", "infrastructure_retry_advised", delay)
    return _decision("abstain", "retry_guidance_invalid")


def _token_identity(value, chain=None):
    if type(value) is not str:
        return None
    if chain != "solana" and _EVM_ADDRESS.fullmatch(value):
        return value.lower()
    if chain not in (None, "solana") or not 32 <= len(value) <= 44:
        return None
    decoded = 0
    for char in value:
        digit = _BASE58.find(char)
        if digit < 0:
            return None
        decoded = decoded * 58 + digit
    leading_zeroes = len(value) - len(value.lstrip("1"))
    return value if leading_zeroes + (decoded.bit_length() + 7) // 8 == 32 else None


def _route_with_context(payload, retry_attempted, expected_chain=None, expected_address=None):
    if type(retry_attempted) is not bool:
        return _decision("abstain", "invalid_retry_context")
    if expected_chain is not None:
        if type(expected_chain) is not str or expected_chain not in _SUPPORTED_CHAINS:
            return _decision("abstain", "invalid_expected_chain")
        evidence = payload.get("evidence")
        observed = evidence.get("chain_searched") if type(evidence) is dict else None
        if type(observed) is not str or observed not in _SUPPORTED_CHAINS:
            return _decision("abstain", "chain_context_unavailable")
        if observed != expected_chain:
            return _decision("abstain", "assessment_chain_mismatch")
        pair = evidence.get("best_pair")
        if type(pair) is dict and "chain" in pair and pair["chain"] != observed:
            return _decision("abstain", "assessment_chain_unconfirmed")
        if "network_selection" in payload:
            selection = payload["network_selection"]
            if (type(selection) is not dict or selection.get("status") != "matched"
                    or selection.get("requested_chain") != expected_chain
                    or selection.get("returned_chain") != observed):
                return _decision("abstain", "assessment_chain_unconfirmed")
    if expected_address is not None:
        target = _token_identity(expected_address, expected_chain)
        if target is None:
            return _decision("abstain", "invalid_expected_address")
        observed_address = _token_identity(payload.get("address"), expected_chain)
        if observed_address is None:
            return _decision("abstain", "address_context_unavailable")
        if observed_address != target:
            return _decision("abstain", "assessment_address_mismatch")
    result = _route(payload)
    if retry_attempted and result["action"] == "retry":
        return _decision("abstain", "retry_budget_exhausted")
    return result


def route_http(payload, http_status=200, *, retry_attempted=False, expected_chain=None, expected_address=None):
    """Read routing fields and optional caller identity; never retain response content."""
    if type(http_status) is not int or http_status != 200 or type(payload) is not dict or "error" in payload:
        return _decision("abstain", "invalid_envelope")
    return _route_with_context(payload, retry_attempted, expected_chain, expected_address)


def route_mcp(envelope, http_status=200, *, retry_attempted=False, expected_chain=None, expected_address=None):
    """Use structuredContent only; any transport/top-level/tool error wins first."""
    if (type(http_status) is not int or http_status != 200
            or type(envelope) is not dict or "error" in envelope):
        return _decision("abstain", "invalid_envelope")
    result = envelope.get("result")
    if (type(result) is not dict or ("isError" in result and result["isError"] is not False)
            or ("resultType" in result and result["resultType"] != "complete")):
        return _decision("abstain", "invalid_envelope")
    payload = result.get("structuredContent")
    if type(payload) is not dict:
        return _decision("abstain", "invalid_envelope")
    return _route_with_context(payload, retry_attempted, expected_chain, expected_address)


def _emit(value):
    print(json.dumps(value, ensure_ascii=True, sort_keys=True, allow_nan=False))


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Ordinary argparse diagnostics may echo private argument values.
        _emit({"error": "arguments_refused"})
        raise SystemExit(2)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate_json_key")
        value[key] = item
    return value


def _nonfinite(value):
    raise ValueError("nonfinite_json")


def _http_status(value):
    if len(value) != 3 or any(char < "0" or char > "9" for char in value):
        raise argparse.ArgumentTypeError("invalid_http_status")
    status = int(value)
    if not 100 <= status <= 599:
        raise argparse.ArgumentTypeError("invalid_http_status")
    return status


def main(argv=None):
    parser = _Parser(prog="assessment_policy", description=__doc__, allow_abbrev=False)
    parser.add_argument("--transport", required=True, choices=("http", "mcp"))
    parser.add_argument("--http-status", type=_http_status, default=200, metavar="STATUS",
                        help="Actual three-digit HTTP status; defaults to 200 for local fixtures")
    parser.add_argument("--retry-attempted", action="store_true",
                        help="The caller already used its one permitted retry for this assessment")
    parser.add_argument("--expected-chain", default=None, metavar="CHAIN",
                        help="Require the response to identify this supported canonical chain")
    parser.add_argument("--expected-address", default=None, metavar="ADDRESS",
                        help="Require the response to identify this complete token address")
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read(BYTE_CAP + 1)
        if len(raw) > BYTE_CAP:
            raise ValueError("input_too_large")
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_nonfinite)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
        _emit({"error": "input_refused"})
        return 1
    route = route_http if args.transport == "http" else route_mcp
    result = route(payload, args.http_status, retry_attempted=args.retry_attempted,
                   expected_chain=args.expected_chain, expected_address=args.expected_address)
    _emit(result)
    # A valid abstention is a policy result, not a command failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
