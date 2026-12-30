# Usage report storage domains

## Who can see a report

Scheduled and manual checks run `python bench/usage_core.py --days 14` by
default. The workflow accepts 1 to 31 completed UTC days ending at midnight
today. The core check reconciles two sets of aggregate counts for the same
window. An observed empty window passes. Missing or inconsistent counts and
any v2 or unsupported rows fail the check. Only legacy rows have measured
tool outcomes. Selecting `detailed_usage` on a manual run adds the independent
rolling-window diagnostic with its original limits. Both jobs publish only
a status line and keep reports out of logs, summaries and artifacts. The
separate opt-in operational check publishes aggregate evidence.

For a detailed report, run `python bench/usage.py --days 14` in a private
terminal with authorized Analytics read access. Keep any saved output outside
the checkout. Historical client labels may identify integrations. A later query
uses a new rolling window and cannot reproduce an earlier report exactly.

The server writer keeps the legacy field positions. Only recognized method, tool, outcome and
client labels are eligible for new rows. An unknown method uses `?` in both the row and
the sampling index. An unrecognized tool name leaves the tool field empty. An unrecognized
integration name leaves the client field empty, even with a recognizable User-Agent.
Self traffic stays separate, including same-site demos. A handshake declaration only
applies to that message. These labels describe requests and cannot identify unique callers.

The candidate `calls-v2-io` writer, collection format and standalone decoder are
not enabled by this reporter. Historical data has not been rewritten or anonymized. Preparing
this consumer does not establish deployed new-format data, acquisition completeness, new
timing measurements or full provider SQL qualification.

## Recorded assessment errors

The local writer appends one numeric `double3` only when the existing event has
`blob1=tools/call`, `blob2=assess_token_risk` and `double2=1`. The index, six blobs,
count, error flag, version domain and historical usage gate stay unchanged. Missing or
zero means uninstrumented. A code identifies the branch reached first, without
establishing who called, who was at fault or which provider was involved.

| double3 | Branch |
| --- | --- |
| 101 | Dispatcher rejected non-object arguments |
| 102 | Address missing or blank |
| 103 | Non-string address, including explicit null |
| 104 | Address validator rejected nonblank text |
| 105 | Invalid network name, conflicting aliases or no supported network in strict mode |
| 106 | Strict flag was not a boolean |
| 107 | Unsupported pool or venue selector |
| 108 | Reference pool lacked a network or strict mode, or its ID was invalid |
| 109 | Requested network could not be confirmed (`AssessmentScopeError`) |
| 110 | Other `ValueError`, origin unresolved |
| 111 | Tool execution exception |
| 112 | Rate limiter refused the call |
| 113 | Recorded internal dispatch failure in a batch |
| 114 | Misplaced or conflicting assessment scope outside `params.arguments` or a lone `chain` inside it |
| 199 | Recorded assessment error without a recognized class |

Successes including `unknown`, notifications, invalid IDs, unnamed calls, other tools
and HTTP routes get no code. Early protocol or header rejections, including stateless
non-object arguments, and unrecorded single-request dispatch exceptions still create
no event. Sampling and failed or absent writes can leave gaps. Counts describe the
recorded sample only.

## Projected domains and local evidence

Interactive queries use this fixed projection as `storage_schema`:

```sql
if(blob7 = '', 'legacy-v1', if(blob7 = 'calls-v2-io', 'calls-v2-io', 'unsupported'))
```

An absent projected alias is malformed, never inferred legacy. Unrecognized projected
markers are reduced to `unsupported`; their raw values are not displayed. The physical
old-column behavior and complete provider query execution need separate qualification.
Q2, Q3 and Q4 restrict `blob7 = ''` before the original grouping, ranking and limits.
Their returned nonlegacy rows are malformed rather than eligible legacy evidence.

`external_callers`, `tool_callers`, `caller_profile` and `unattributable_calls` accept an
optional keyword-only `domain_out` dictionary. It belongs to one invocation, with entries
keyed by query ID. Metadata records the declared window, observed/empty/failed/malformed/
truncated state, normalized positive-group counts, returned group count and cap caveat before
self, country, empty-client or tool filtering. Q1 metadata includes handshake events and
survives later empty lists. A skipped profile is explicitly `not_queried`.

Valid legacy calls retain their original list/dictionary/integer shapes. Failed or malformed
replies return `None`, including profile failure. An observed empty list remains distinct.
Aggregates must be finite nonnegative numeric values. A valid zero event result ends after
Q1 and says nothing about people, natural demand or whether collection is complete.

## Query scopes and presentation

| Slots | Evidence scope | Reporting constraint |
| --- | --- | --- |
| Q1 | Original raw time window, grouped by domain | Provider event counts and recorded error flags; distinct labels/countries only within legacy, never pooled identities or availability |
| Q2 | Legacy raw-window connection labels, original limit 500 | Self-description after original filters, not unique customers or all current clients |
| Q3 | Legacy weighted tool groups after the unchanged attribution floor, limit 200 | Original eligible legacy caller inputs only |
| Q4 | Legacy profiles in the same gate window, limit 1000, only when Q3 has eligible tools | Failure cannot become a fabricated empty profile or a negative result |
| Q5 | Original weighted pre-floor complement, grouped by domain | Original evidence-base wording is prefixed as legacy-only; v2/unsupported contributions stay separate |
| Q6 | Original weighted gate-window tool predicate | Separate legacy named nonself, self, no-client, v2 and unsupported groups; compare only legacy named nonself with Q3 |
| Q7-Q11 | Raw-window top event-tool/client/country/verdict/reason groups, original combined limit 8 each | Version-scoped bounded context, not complete per-version, request or whole-ingress coverage |

Q6 uses the accepted SQL cohort predicates on the actual writer's canonical label domain.
It does not introduce SQL case/whitespace normalization or a new identity rule. A residual
can reflect caps, inconsistent groups or separate query snapshots; it is unresolved and is
never assigned to self. V2 anonymous events and no-client rows are not self evidence.

Each section displays its own failure, malformed, empty, not-queried or capped state. Valid
neighboring sections remain visible. Reaching a limit is incomplete coverage even when later
filters discard every row. V2 client/country values are excluded from identity presentation;
these dimensions are `not_recorded`, including handshake-only and capped reports. Unsupported
breakdown values are not displayed. V2 tool/status labels use finite candidate vocabularies;
reason display accepts only the bound finite heads, drivers, gap dimensions/classes and
provider HTTP status words, with `other` for any invalid component. No raw provider error
body is printed. The legacy unknown-country correction is historical, not a promise that
new rows carry a country. A legacy named demo profile cannot be inferred from a v2 bucket.

## Historical instrument and execution boundary

The original historical rule remains callable with unchanged eligible legacy inputs, its
original source, attribution floor, fixed parameters and ambiguity/self handling. Its
YES/NEAR/NO lines are labeled as a legacy segment, including a bounded subset when capped.
No legacy domain or unavailable caller/profile evidence means no historical evaluation.
Current adoption is always `not_evaluated`; the interactive report issues no new strategy
directive. Legacy label cardinalities do not measure current people or customers.

Request order, transport and timeout are unchanged: no credentials means zero requests;
Q1 empty/failure means one; nonempty reporting uses ten slots without eligible legacy tools
or eleven with their existing profile slot. There is no retry, fallback probe or metadata
request. Interactive exit is 2 for missing credentials, 1 for a failed, malformed, capped
or unsupported report section, and otherwise 0. Success describes the returned evidence
only. The production verdict function and its three weighted seven-day queries, only-CI
exclusion, floors and bands are unchanged and use their original separate exit behavior.

Focused synthetic verification does not establish independent source acceptance, complete
SQL runtime qualification, full checks, CI, production collection or publication readiness.
