# Independent snapshot fallback

The existing Worker has a scheduled handler at `17 5,11,17,23 * * *` UTC. It reads
`bench/snapshots/complete-pass.json` from the public `master` archive. If that marker
has no complete observation in the current slot, it dispatches only
`jakegu1/vetagent`, `snapshot.yml`, `master`, with `backup: true`.

Slots retain the existing UTC anchor: 02:23, 08:23, 14:23 and 20:23. Execution time
determines the current slot; a late trigger never claims to recover a missed one.
The 20:23 slot spans midnight. The independent opportunity precedes the existing
GitHub 05:47/11:47/17:47/23:47 retry, which is unchanged.

## Evidence and duplicate requests

Before committing pool observations, `snapshot_health.py --write-backup-marker`
groups current-slot manifests by their actual `seen_at` timestamps and calls the
existing `snapshot._coverage` validator. Its small marker records the latest
complete pass in that slot, or null. A later incomplete pass does not erase a
complete one; missing pages from different passes cannot fill each other's gaps.
The marker and observations enter the same pool-preservation commit. Summary
failure must not prevent raw observations from being committed.

The Worker only checks the marker's schema and UTC timestamps, not page coverage.
It does not record dispatch acknowledgements as observations. A missing marker
(404, including bootstrap) can request a dispatch. Other read failures, invalid
markers, redirects, and future evidence fail the scheduled invocation without
dispatching. A missing credential also fails explicitly. No response bodies,
credentials, or arbitrary network exception text are logged.

The existing `snapshot` workflow concurrency group serializes collection. The
backup plan checks out the latest branch ref, requires `master`, and recomputes
coverage from actual manifests, ignoring the derived marker. Thus duplicate
dispatches before a new marker is published can queue, but a later plan skips
collection once a complete observation is committed. Two failed passes can still
lead to another collection attempt. This is collection deduplication, not a claim
of exactly-once workflow dispatch. Normal manual dispatch remains a forced pass;
natural schedules retain their existing latest-pass health decision.

## Activation and acceptance

The supervisor/Owner configures `VETAGENT_SNAPSHOT_DISPATCH_TOKEN` privately in
Cloudflare. Use a dedicated credential scoped to this repository with GitHub
Actions write permission. It is sent only to the fixed GitHub API dispatch URL,
with redirects disabled. Public marker reads are unauthenticated. Never copy a
developer's personal `gh` token into Worker secrets.

Merging the Worker/config changes follows the existing production deployment
workflow. Deployment, secret installation and a real scheduled smoke check are
separate acceptance steps; a green branch build alone does not prove them.
Verify a healthy-slot skip, a missing-slot accepted dispatch, the GitHub plan's
decision and actual newly archived coverage. A 204 response proves only dispatch
acceptance. A 401/403 is a credential/permission failure, not an empty archive.

No database, additional service, public HTTP trigger route, automatic token
provisioning or new collection source is introduced. To disable the fallback,
remove its configured cron trigger; natural/manual collection is independent.
