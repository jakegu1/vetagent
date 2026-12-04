"""Independent scheduled fallback. No HTTP route, mutable state or collection code."""

import asyncio
import json
from datetime import datetime, timezone

from snapshot_schedule import marker_due, slot_start

MARKER_URL = "https://raw.githubusercontent.com/jakegu1/vetagent/master/bench/snapshots/complete-pass.json"
DISPATCH_URL = "https://api.github.com/repos/jakegu1/vetagent/actions/workflows/snapshot.yml/dispatches"
MAX_MARKER_BYTES = 8192
TIMEOUT = 15


async def _read_marker(response):
    # workers.Response.body is a JS ReadableStream. Bound the body as it arrives,
    # rather than buffering arbitrary content and truncating after allocation.
    reader = response.body.getReader()
    data = bytearray()
    try:
        while True:
            chunk = await reader.read()
            if chunk.done:
                break
            if len(data) + chunk.value.length > MAX_MARKER_BYTES:
                raise ValueError("snapshot marker too large")
            data.extend(chunk.value.to_py())
        return json.loads(data.decode("utf-8"))
    finally:
        try:
            await asyncio.wait_for(reader.cancel(), timeout=1)
        finally:
            reader.releaseLock()


async def run(env, *, now=None, fetch=None):
    """Use execution time, never backdate a delayed scheduled invocation.

    Repeated invocations may request the same work before the marker is committed.
    The serialized GitHub plan rechecks real manifests at its current branch head;
    dispatch acknowledgement itself never marks a slot complete.
    """
    token = getattr(env, "VETAGENT_SNAPSHOT_DISPATCH_TOKEN", None)
    if not isinstance(token, str) or not token.strip():
        raise RuntimeError("snapshot backup: dispatch credential unavailable")
    if fetch is None:
        from workers import fetch
    now = datetime.now(timezone.utc) if now is None else now
    start = slot_start(now).isoformat()
    try:
        response = await asyncio.wait_for(fetch(
            MARKER_URL + "?checked=" + str(int(now.timestamp())),
            headers={"Accept": "application/json", "Cache-Control": "no-cache"},
            redirect="manual"), timeout=TIMEOUT)
    except Exception:
        raise RuntimeError("snapshot backup: marker unavailable") from None
    if response.status == 404:
        due = True  # No marker yet, e.g. first deployment; GitHub still rechecks.
    elif response.status == 200:
        try:
            marker = await asyncio.wait_for(_read_marker(response), timeout=TIMEOUT)
            due = marker_due(marker, now=now)
        except Exception:
            raise RuntimeError("snapshot backup: marker unavailable") from None
    else:
        raise RuntimeError("snapshot backup: marker HTTP %d" % response.status)
    if not due:
        return {"status": "already_complete", "slot_start": start}
    try:
        response = await asyncio.wait_for(fetch(
            DISPATCH_URL, method="POST", redirect="manual",
            headers={"Accept": "application/vnd.github+json",
                     "Content-Type": "application/json", "User-Agent": "vetagent-snapshot-backup",
                     "X-GitHub-Api-Version": "2022-11-28", "Authorization": "Bearer " + token},
            body=json.dumps({"ref": "master", "inputs": {"backup": True}})), timeout=TIMEOUT)
    except Exception:
        # Do not retry an ambiguous POST: it may already have been accepted.
        raise RuntimeError("snapshot backup: dispatch unavailable") from None
    if response.status != 204:
        raise RuntimeError("snapshot backup: dispatch HTTP %d" % response.status)
    return {"status": "dispatched", "slot_start": start}
