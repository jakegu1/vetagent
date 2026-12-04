"""Offline contract for the independent, fixed-master snapshot fallback."""

import asyncio
import importlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "bench")]
import snapshot_health as health


def instant(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc)


NOW = instant("2026-12-04T05:17:00+00:00")


def manifest(seen="2026-12-04T03:00:00+00:00", *, missing=False):
    rows = [dict(seen_at=seen, chain="eth", chains=["eth"], kind=kind,
                 page=page, pages=pages, rows=1, outcome="ok")
            for kind, pages in (("new", 2), ("trending", 1))
            for page in range(1, pages + 1)]
    return rows[:-1] if missing else rows


def archive(directory, rows, day="2026-12-04"):
    Path(directory, "runs-" + day + ".ndjson").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def marker(seen="2026-12-04T03:00:00+00:00"):
    return {"schema": 1, "generated_at": NOW.isoformat(),
            "latest_complete_seen_at": seen}


class Reader:
    def __init__(self, body):
        self.chunks = [body]
        self.cancelled = False

    async def read(self):
        if not self.chunks:
            return types.SimpleNamespace(done=True)
        value = self.chunks.pop(0)
        return types.SimpleNamespace(done=False, value=types.SimpleNamespace(
            length=len(value), to_py=lambda: value))

    async def cancel(self):
        self.cancelled = True

    def releaseLock(self):
        pass


class Reply:
    def __init__(self, status=200, data=None, body=None):
        self.status = status
        self.reader = Reader(body if body is not None else json.dumps(data).encode())
        self.body = types.SimpleNamespace(getReader=lambda: self.reader)


class BackupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backup = importlib.import_module("snapshot_backup")
        cls.schedule = importlib.import_module("snapshot_schedule")

    def test_slot_boundaries_and_offset_normalization(self):
        for now, expected in (
            ("2026-12-04T02:22:59+00:00", "2026-12-03T20:23:00+00:00"),
            ("2026-12-04T02:23:00+00:00", "2026-12-04T02:23:00+00:00"),
            ("2026-12-04T08:23:00+00:00", "2026-12-04T08:23:00+00:00"),
            ("2026-12-05T00:10:00+00:00", "2026-12-04T20:23:00+00:00"),
            ("2026-12-04T13:17:00+08:00", "2026-12-04T02:23:00+00:00"),
        ):
            with self.subTest(now=now):
                self.assertEqual(self.schedule.slot_start(instant(now)).isoformat(), expected)
        with self.assertRaises(ValueError):
            self.schedule.slot_start(datetime(2026, 12, 4))

    def test_marker_is_derived_from_any_complete_pass_not_latest_only(self):
        with tempfile.TemporaryDirectory() as directory:
            archive(directory, manifest() + manifest("2026-12-04T04:00:00+00:00", missing=True))
            value = health.backup_marker(directory, now=NOW)
            self.assertEqual(value, marker())
            self.assertFalse(health.backup_collection_due(directory, now=NOW))
            # Characterize the natural-trigger contract, which remains latest-pass based.
            self.assertTrue(health.collection_due(directory, now=NOW))
            with patch.object(health.snapshot, "_coverage", return_value=(0, 0, 1, {})):
                self.assertIsNone(health.backup_marker(directory, now=NOW)["latest_complete_seen_at"])

    def test_missing_pages_old_day_empty_and_corrupt_data_never_claim_complete(self):
        for rows in ([], manifest(missing=True), manifest("2026-12-03T03:00:00+00:00")):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                archive(directory, rows)
                self.assertTrue(health.backup_collection_due(directory, now=NOW))
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "runs-2026-12-04.ndjson").write_text("{broken", encoding="utf-8")
            self.assertTrue(health.backup_collection_due(directory, now=NOW))
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(health.backup_collection_due(directory, now=NOW))

    def test_previous_day_in_current_slot_and_distinct_passes_are_not_combined(self):
        with tempfile.TemporaryDirectory() as directory:
            archive(directory, manifest("2026-12-03T23:50:00+00:00"), "2026-12-03")
            self.assertFalse(health.backup_collection_due(directory, now=instant("2026-12-04T00:15:00+00:00")))
        with tempfile.TemporaryDirectory() as directory:
            rows = manifest()[:-1] + manifest("2026-12-04T04:00:00+00:00")[-1:]
            archive(directory, rows)
            self.assertTrue(health.backup_collection_due(directory, now=NOW))
        with tempfile.TemporaryDirectory() as directory:
            archive(directory, manifest("2026-12-04T06:00:00+00:00"))
            self.assertTrue(health.backup_collection_due(directory, now=NOW))

    def test_marker_writer_and_cli_recheck_real_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            archive(directory, manifest())
            with patch.object(health, "datetime") as clock:
                clock.now.return_value = NOW
                clock.fromisoformat.side_effect = datetime.fromisoformat
                self.assertEqual(health.main(["--archive-dir", directory, "--write-backup-marker"]), 0)
                stream = io.StringIO()
                with patch("sys.stdout", stream):
                    self.assertEqual(health.main(["--archive-dir", directory, "--backup-due"]), 0)
            generated = json.loads(Path(directory, "complete-pass.json").read_text(encoding="utf-8"))
            self.assertEqual(generated, marker())
            self.assertEqual(stream.getvalue().strip(), "false")
            archive(directory, manifest(missing=True))
            # A fabricated/stale marker cannot fool the GitHub manifest recheck.
            self.assertTrue(health.backup_collection_due(directory, now=NOW))

    def invoke(self, responses, *, now=NOW, token="test-only-secret"):
        calls = []
        async def fetch(url, **kwargs):
            calls.append((url, kwargs))
            reply = responses.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return reply
        env = types.SimpleNamespace(VETAGENT_SNAPSHOT_DISPATCH_TOKEN=token)
        result = asyncio.run(self.backup.run(env, now=now, fetch=fetch))
        return result, calls

    def test_complete_marker_skips_dispatch_and_auth_is_not_sent_to_public_read(self):
        result, calls = self.invoke([Reply(data=marker())])
        self.assertEqual(result["status"], "already_complete")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("Authorization", calls[0][1]["headers"])

    def test_missing_stale_and_incomplete_markers_dispatch_only_fixed_master(self):
        for response in (Reply(404), Reply(data=marker(None)),
                         Reply(data=marker("2026-12-03T21:00:00+00:00"))):
            with self.subTest(response=response):
                result, calls = self.invoke([response, Reply(204)])
                self.assertEqual(result["status"], "dispatched")
                self.assertEqual(calls[-1][0], "https://api.github.com/repos/jakegu1/vetagent/actions/workflows/snapshot.yml/dispatches")
                self.assertEqual(calls[-1][1]["method"], "POST")
                self.assertEqual(json.loads(calls[-1][1]["body"]),
                                 {"ref": "master", "inputs": {"backup": True}})
                self.assertEqual(calls[-1][1]["redirect"], "manual")
                self.assertEqual(calls[-1][1]["headers"]["Authorization"], "Bearer test-only-secret")

    def test_repeated_dispatch_is_safe_after_observation_and_midnight_is_not_stale(self):
        self.invoke([Reply(404), Reply(204)])
        result, calls = self.invoke([Reply(data=marker())])
        self.assertEqual(result["status"], "already_complete")
        self.assertEqual(len(calls), 1)
        value = {"schema": 1, "generated_at": "2026-12-04T23:55:00+00:00",
                 "latest_complete_seen_at": "2026-12-04T23:40:00+00:00"}
        result, calls = self.invoke([Reply(data=value)], now=instant("2026-12-05T00:10:00+00:00"))
        self.assertEqual(result["status"], "already_complete")

    def test_unknown_reads_auth_failures_and_invalid_markers_fail_without_dispatch(self):
        for reply in (Reply(401), Reply(403), Reply(429), Reply(500), Reply(302),
                      Reply(body=b"{broken"), Reply(body=b"x" * 8193),
                      Reply(data={}), Reply(data=marker("2026-12-04T08:00:00+00:00")),
                      OSError("test-only-secret must not escape")):
            with self.subTest(reply=reply):
                calls = []
                async def fetch(url, **kwargs):
                    calls.append(url)
                    if isinstance(reply, BaseException):
                        raise reply
                    return reply
                with self.assertRaises(RuntimeError) as error:
                    asyncio.run(self.backup.run(types.SimpleNamespace(VETAGENT_SNAPSHOT_DISPATCH_TOKEN="test-only-secret"), now=NOW, fetch=fetch))
                self.assertEqual(len(calls), 1)
                self.assertNotIn("test-only-secret", str(error.exception))
        for status in (401, 403, 429, 500, 302):
            with self.subTest(dispatch_status=status), self.assertRaises(RuntimeError):
                self.invoke([Reply(404), Reply(status)])
        with self.assertRaises(RuntimeError):
            self.invoke([], token="")

    def test_scheduled_entrypoint_and_workflow_seams(self):
        stub = types.ModuleType("workers")
        stub.WorkerEntrypoint = type("WorkerEntrypoint", (), {})
        stub.Response = type("Response", (), {})
        with patch.dict(sys.modules, {"workers": stub}):
            entry = importlib.import_module("entry")
        worker = entry.Default()
        worker.env = types.SimpleNamespace()
        async def invoke(env, **kwargs):
            self.assertIs(env, worker.env)
            return {"status": "already_complete"}
        with patch.object(self.backup, "run", side_effect=invoke) as call:
            asyncio.run(worker.scheduled(types.SimpleNamespace(scheduledTime=0), worker.env, object()))
            self.assertEqual(call.call_count, 1)
        config = (ROOT / "wrangler.jsonc").read_text(encoding="utf-8")
        self.assertIn('"17 5,11,17,23 * * *"', config)
        wf = (ROOT / ".github/workflows/snapshot.yml").read_text(encoding="utf-8")
        self.assertIn("backup:", wf)
        self.assertIn("default: false", wf)
        self.assertIn("--backup-due", wf)
        self.assertIn("/src/snapshot_schedule.py", wf)
        self.assertIn("--write-backup-marker", wf)
        self.assertLess(wf.index("--write-backup-marker"), wf.index('snapshot-commit.sh "pools"'))
        self.assertIn("group: snapshot", wf)
        self.assertIn("cancel-in-progress: false", wf)
        self.assertIn("ref: ${{ github.ref }}", wf)
        self.assertNotIn("snapshot_backup", (ROOT / "src/entry.py").read_text(encoding="utf-8").split("async def fetch", 1)[1])

    def test_actual_plan_shell_keeps_manual_and_natural_behavior_and_rechecks_backup(self):
        from test_bot_commits_stay_green import _find_bash
        bash, folders, _ = _find_bash()
        wf = (ROOT / ".github/workflows/snapshot.yml").read_text(encoding="utf-8")
        plan = wf.split("id: slot", 1)[1].split("        env:", 1)[0]
        script = "\n".join(line[10:] for line in plan.splitlines() if line.startswith("          "))
        shim = 'python3() { echo "CHECK:$*" >&2; echo "$TEST_DUE"; }; git() { echo fixture-head; };\n'
        for event, backup, due, ref, expected, command in (
            ("workflow_dispatch", "false", "false", "refs/heads/feature", "true", None),
            ("schedule", "false", "false", "refs/heads/master", "false", "--collection-due"),
            ("workflow_dispatch", "true", "false", "refs/heads/master", "false", "--backup-due"),
            ("workflow_dispatch", "true", "true", "refs/heads/master", "true", "--backup-due"),
        ):
            with self.subTest(event=event, backup=backup, due=due), tempfile.TemporaryDirectory() as directory:
                output = Path(directory, "output")
                env = dict(os.environ, GITHUB_EVENT_NAME=event, BACKUP=backup, TEST_DUE=due,
                           GITHUB_REF=ref, GITHUB_OUTPUT=output.as_posix(), SCHEDULE="fixture")
                env["PATH"] = os.pathsep.join(folders + [env.get("PATH", "")])
                proc = subprocess.run([bash, "-c", shim + script], env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(output.read_text().strip(), "collect=" + expected)
                if command:
                    self.assertIn(command, proc.stderr)
                else:
                    self.assertNotIn("CHECK:", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
