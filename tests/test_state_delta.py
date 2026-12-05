"""Loopback polling and current-source checks against a synthetic workspace."""

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from app import Handler, LocalServer
from desk import Desk
from desk_views import note_card
from state_delta import FILE_CHECK_INTERVAL, WorkspaceRevision


class DesktopPollTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.desk = Desk(Path(directory), mode="workspace")
        self.clock = 999.0
        self.server = LocalServer(("127.0.0.1", 0), Handler)
        self.server.desk = self.desk
        self.server.storage = {"label": "Isolated test workspace"}
        self.server.revision = self.enterContext(
            WorkspaceRevision(self.desk, clock=lambda: self.clock)
        )
        self.address = f"127.0.0.1:{self.server.server_port}"
        self.server.allowed_hosts = {self.address}
        worker = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}
        )
        worker.start()

        def stop():
            self.server.shutdown()
            self.server.server_close()
            worker.join(2)

        self.addCleanup(stop)

    def snapshot(self, tag=None, *, route="/api/state", body=None):
        connection = http.client.HTTPConnection(self.address, timeout=2)
        try:
            headers = {"If-None-Match": tag} if tag else {}
            if body is not None:
                headers["Content-Type"] = "application/json"
            connection.request(
                "GET" if body is None else "POST",
                route,
                body=json.dumps(body) if body is not None else None,
                headers=headers,
            )
            response = connection.getresponse()
            return response.status, response.getheader("ETag"), response.read()
        finally:
            connection.close()

    def test_unchanged_poll_skips_state_and_returns_empty_body(self):
        self.desk.state()  # Reconcile the vault's persisted source scopes on first read.
        with patch.object(self.desk, "state", wraps=self.desk.state) as build:
            code, tag, body = self.snapshot()
            self.assertEqual(code, 200)
            self.assertTrue(tag)
            self.assertEqual(json.loads(body)["mode"], "workspace")
            self.assertEqual(self.snapshot(tag), (304, tag, b""))
            self.assertEqual(build.call_count, 1)

    def test_compact_note_keeps_populated_workflow_metadata(self):
        note = {
            "authority": "human",
            "title": "Example",
            "note_kind": "",
            "modified_at": "",
        }
        compact = note_card(note)
        self.assertEqual(compact["authority"], "human")
        self.assertNotIn("note_kind", compact)
        self.assertNotIn("modified_at", compact)
        when = "2026-12-05T12:30:00Z"
        decision = note_card({**note, "note_kind": "decision", "modified_at": when})
        self.assertEqual(decision["note_kind"], "decision")
        self.assertEqual(decision["modified_at"], when)

    def test_compact_state_and_explicit_inspections(self):
        root = self.desk.vault.root / "docs"
        for number in range(24):
            (root / f"{number:02d}.md").write_text(
                f"# Synthetic note {number:02d}\n\n" + "a" * 500 + " Complete body.",
                encoding="utf-8",
            )
        identity = "local:docs/23.md"
        with self.desk.tx(write=True) as db:
            db.execute(
                "insert into vault_sync values(?,?,?)",
                (
                    "Gmail",
                    json.dumps("private-cursor-marker"),
                    "2026-12-03T06:00:00+00:00",
                ),
            )
            note = next(
                item for item in self.desk.vault.evidence(db) if item["id"] == identity
            )
            body = "Draft body only on inspection."
            trace = [
                {"stage": "drafting", "instructions": "Captured writer instructions."}
            ]
            job_data = {
                "legacy": False,
                "prompt": "Draft a brief with the synthetic note.",
                "profile": {"org": "Synthetic", "email": "", "person": "", "deal": ""},
                "body": body,
                "pack": [note],
                "trace": trace,
            }
            db.execute(
                "insert into jobs values(?,?,?,?,?,?,?)",
                (
                    "synthetic",
                    "session",
                    "all",
                    "brief",
                    "ready",
                    "2026-12-03T05:00:00+00:00",
                    json.dumps(job_data),
                ),
            )
            db.execute(
                "insert into outbox values(?,?,?,?)",
                (
                    "synthetic",
                    "Drive documents",
                    "2026-12-03T05:00:00+00:00",
                    json.dumps(
                        {
                            "title": "An approved item",
                            "mode": "live",
                            "body": body,
                            "_delivery_binding": {"connection_id": "hidden"},
                        }
                    ),
                ),
            )
            db.execute(
                "insert into edits(job,stamp,before,after) values(?,?,?,?)",
                ("synthetic", "2026-12-03T05:00:00+00:00", "Before text", "After text"),
            )
        inference = {
            "model": "gemma4:26b",
            "system": "Separate model instructions.",
            "prompt": '{"prompt": "Local inference fixture details."}',
        }
        self.desk.harness.inference_archive.record(
            job="synthetic",
            phase="drafting",
            stage_key="fixture",
            role="writer",
            payload=inference,
            revision="f" * 64,
            revision_observed=True,
            seconds=0.25,
            outcome="completed",
            response="Local response.",
        )
        code, full_tag, raw = self.snapshot()
        full = json.loads(raw)
        self.assertEqual(code, 200)
        self.assertEqual(full["jobs"][0]["trace"], trace)
        self.assertIn(b"private-cursor-marker", raw)
        code, compact_tag, raw = self.snapshot(
            full_tag, route="/api/state?view=desktop"
        )
        compact = json.loads(raw)
        self.assertEqual(code, 200)
        self.assertNotEqual(compact_tag, full_tag)
        self.assertTrue(compact["compact"])
        self.assertEqual(len(compact["records"]), 24)
        self.assertNotIn("trace", compact["jobs"][0])
        self.assertNotIn("pack", compact["jobs"][0])
        self.assertNotIn("body", compact["outbox"][0]["payload"])
        self.assertNotIn("before", compact["edits"][0])
        self.assertEqual(compact["jobs"][0]["revision"], full["jobs"][0]["revision"])
        self.assertNotIn(b"private-cursor-marker", raw)
        self.assertNotIn(b"Complete body.", raw)
        self.assertNotIn(b"Local inference fixture details.", raw)
        self.assertEqual(
            self.snapshot(compact_tag, route="/api/state?view=desktop"),
            (304, compact_tag, b""),
        )

        for endpoint, params, property_name, expected in (
            ("note", {"id": identity}, "body", note["body"]),
            ("job", {"id": "synthetic"}, "pack", [note]),
            ("trace", {"id": "synthetic"}, "trace", trace),
            (
                "delivery",
                {"id": "synthetic", "destination": "Drive documents"},
                "payload",
                {"title": "An approved item", "mode": "live", "body": body},
            ),
            ("edit", {"id": 1}, "after", "After text"),
        ):
            with self.subTest(endpoint=endpoint):
                code, _, raw = self.snapshot(
                    route=f"/api/{endpoint}?{urlencode(params)}"
                )
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(raw)[property_name], expected)

        code, _, raw = self.snapshot(route="/api/trace?id=synthetic")
        self.assertEqual(code, 200)
        (inference_report,) = json.loads(raw)["inferences"]
        self.assertNotIn(b"Local inference fixture details.", raw)
        code, _, raw = self.snapshot(
            route=f"/api/inference?id=synthetic&call={inference_report['id']}"
        )
        self.assertEqual(code, 200)
        self.assertEqual(
            json.loads(raw), {"request": inference, "response": "Local response."}
        )

        code, _, raw = self.snapshot(
            route="/api/action?view=desktop",
            body={"action": "search", "query": "Synthetic note 23"},
        )
        self.assertEqual(code, 200)
        response = json.loads(raw)
        self.assertTrue(response["compact"])
        self.assertIn(
            identity, {record["id"] for record in response["response"]["sources"]}
        )
        self.assertNotIn(b"Complete body.", raw)

    def test_durable_writes_and_transient_sync_changes_revalidate(self):
        _, before, _ = self.snapshot()
        self.desk.action("session", {"active": True})
        code, after, body = self.snapshot(before)
        self.assertEqual(code, 200)
        self.assertNotEqual(before, after)
        self.assertTrue(json.loads(body)["session"])
        self.desk.sync_requested.clear()
        code, last, body = self.snapshot(after)
        self.assertEqual(code, 200)
        self.assertNotEqual(after, last)
        self.assertFalse(json.loads(body)["syncing"])

    def test_connector_progress_revalidates_live_poll_during_sync(self):
        self.desk.syncing = True
        _, initial, _ = self.snapshot()
        self.desk.sync_progress = {
            "Google Drive": {"backfill": {"unit": "files", "total": 5, "checked": 2}}
        }
        code, tag, body = self.snapshot(initial)
        self.assertEqual(code, 200)
        self.assertNotEqual(tag, initial)
        self.assertEqual(
            json.loads(body)["sync_progress"]["Google Drive"]["backfill"]["checked"], 2
        )

    def test_transcribe_checks_only_the_active_session(self):
        def request():
            connection = http.client.HTTPConnection(self.address, timeout=2)
            try:
                connection.request(
                    "POST",
                    "/api/transcribe",
                    body=b"synthetic recording",
                    headers={"Content-Type": "audio/wav"},
                )
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        self.server.workspace = self.desk.path.parent
        with patch.object(self.desk, "state", side_effect=AssertionError):
            code, response = request()
            self.assertEqual(code, 400)
            self.assertEqual(response["error"], "Start a local session first.")
        self.desk.action("session", {"active": True})
        with (
            patch.object(self.desk, "state", side_effect=AssertionError),
            patch(
                "app.voice.transcribe", return_value="Synthetic spoken request."
            ) as transcribe,
        ):
            code, response = request()
            self.assertEqual(code, 200)
            self.assertEqual(response["text"], "Synthetic spoken request.")
            transcribe.assert_called_once()

    def test_same_size_edit_even_with_restored_mtime_and_removal_revalidate(self):
        note = self.desk.vault.root / "docs" / "Synthetic.md"
        note.write_text("# Synthetic\n\nBudget A\n", encoding="utf-8")
        saved = note.stat()
        _, tag, body = self.snapshot()
        self.assertIn(b"Budget A", body)
        note.write_text("# Synthetic\n\nBudget B\n", encoding="utf-8")
        os.utime(note, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        self.assertEqual(
            (note.stat().st_size, note.stat().st_mtime_ns),
            (saved.st_size, saved.st_mtime_ns),
        )
        self.clock += FILE_CHECK_INTERVAL
        code, next_tag, body = self.snapshot(tag)
        self.assertEqual(code, 200)
        self.assertNotEqual(next_tag, tag)
        self.assertIn(b"Budget B", body)
        note.unlink()
        self.clock += FILE_CHECK_INTERVAL
        code, _, body = self.snapshot(next_tag)
        self.assertEqual(code, 200)
        self.assertNotIn(b"Budget B", body)

    def test_staleness_scopes_shared_accounts_and_checks_full_canonical_digest(self):
        from vault import digest

        first = {
            "id": "first",
            "title": "Schedule",
            "source": "Notes",
            "org": "Atlas",
            "account": "atlas-a",
            "body": "A" * 4100 + "Original detail.",
        }
        unrelated = {**first, "id": "unrelated", "account": "atlas-b"}
        shared = {
            **first,
            "id": "shared",
            "accounts": ["atlas-a", "atlas-b"],
            "account": "atlas-b",
        }
        data = {
            "legacy": False,
            "pack": [
                {
                    **first,
                    "source_digest": digest(first["body"]),
                    "body": first["body"][:4000],
                }
            ],
        }
        row = {"account": "atlas-a"}
        with self.desk.tx() as db:
            self.assertFalse(
                self.desk.changed(db, row, data, records=[first, unrelated])
            )
            changed = {**first, "body": "A" * 4100 + "Revised detail."}
            changes = self.desk.changed(
                db, row, data, records=[changed, unrelated, shared]
            )
        self.assertEqual(
            [(entry["id"], entry["reason"]) for entry in changes],
            [("first", "changed"), ("shared", "added")],
        )
        self.assertEqual(changes[0]["before"], changes[0]["after"])
        self.assertTrue(changes[0]["body_changed"])
