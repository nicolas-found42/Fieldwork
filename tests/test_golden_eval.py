"""Exercise the private golden workflow with a synthetic source snapshot."""

import json
import socket
import stat
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from desk import Desk
from golden_eval import (
    capture,
    generate,
    import_snapshot,
    load_cohort,
    packet,
    save_workspace_cohort,
    score,
)


class GoldenEvaluation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cohort = self.root / "cohort.json"
        self.run = self.root / "run.json"
        self.packet = self.root / "packet.json"
        self.report = self.root / "measurement.json"
        self.review = self.root / "review.json"
        self.audit = self.root / "audit.json"
        self.case = {
            "id": "supplier-review",
            "kind": "brief",
            "org": "Alder Yard Ltd",
            "contact": "Sam Patel",
            "email": "sam@alder-yard.example",
            "prompt": "Write an internal brief for the Alder Yard supplier review.",
            "reference": "A standalone reference withheld from the writer.",
            "must_cover": ["West warehouse"],
            "must_avoid": ["Purchase was approved"],
            "records": [
                {
                    "source": "Meeting transcripts",
                    "title": "Alder Yard supplier review",
                    "body": "Sam Patel approved the west warehouse review.\nThe scope covers two aisles.\nSam Patel asked for the checklist.",
                },
                {
                    "source": "HubSpot",
                    "title": "Supplier renewal",
                    "body": "The supplier renewal remains in discovery.\nThe west warehouse has open review items.",
                    "deal": "Supplier renewal",
                },
            ],
        }
        self.cohort.write_text(
            json.dumps({"origin": "synthetic", "cases": [self.case]})
        )

    def generate(self):
        self.assertEqual(
            generate(
                Namespace(
                    cohort=self.cohort,
                    run=self.run,
                    config=None,
                    scratch=self.root,
                    writer="recorded",
                )
            ),
            0,
        )
        generated = json.loads(self.run.read_text())
        self.assertNotIn(self.case["reference"], self.run.read_text())
        return generated

    def test_offline_generation_review_and_audit_gate_on_separate_receipts(self):
        run = self.generate()
        row = run["rows"][0]
        self.assertEqual(row["stage"], "ready")
        self.assertTrue(row["offline_completed"])
        self.assertIn("west warehouse", row["body"])
        self.assertEqual(
            [artifact["format"] for artifact in row["formats"]], ["md", "docx"]
        )
        packet(Namespace(cohort=self.cohort, run=self.run, out=self.packet, seed=24))
        reviewer_copy = json.loads(self.packet.read_text())[0]
        self.assertEqual(reviewer_copy["id"], row["reader_id"])
        for hidden in ("reference", "must_cover", "must_avoid", "trace", "source_id"):
            self.assertNotIn(hidden, self.packet.read_text())
        args = Namespace(
            cohort=self.cohort,
            run=self.run,
            review=None,
            audit=None,
            out=self.report,
            require_all_outputs=False,
        )
        self.assertEqual(score(args), 1)
        initial = json.loads(self.report.read_text())
        self.assertEqual(initial["cohort_gate"], "unmeasured")
        self.assertEqual(initial["offline_completion"]["rate"], 1.0)
        self.report.unlink()
        identity = {"run_id": run["run_id"], "cohort_sha256": run["cohort_sha256"]}
        self.review.write_text(
            json.dumps(
                {
                    **identity,
                    "reviewer_role": "development",
                    "results": [
                        {
                            "id": row["reader_id"],
                            "decision": "accept",
                            "edited_body": row["body"],
                            "context_complete": True,
                        }
                    ],
                }
            )
        )
        self.audit.write_text(
            json.dumps(
                {
                    **identity,
                    "results": [
                        {
                            "reader_id": row["reader_id"],
                            "missing_required": [],
                            "material_unsupported": [],
                        }
                    ],
                }
            )
        )
        args.review, args.audit = self.review, self.audit
        self.assertEqual(score(args), 0)
        measured = json.loads(self.report.read_text())
        self.assertEqual(measured["cohort_gate"], "pass")
        self.assertEqual(measured["customer_gate"], "unmeasured")
        self.assertEqual(measured["light_edit_acceptance"]["rate"], 1.0)
        self.assertEqual(measured["edit_size"]["rate"], 0.0)
        self.report.unlink()
        args.require_all_outputs = True
        self.assertEqual(score(args), 1)

    def test_changes_to_reference_or_first_draft_invalidate_receipts(self):
        run = self.generate()
        run["rows"][0]["body"] += " Added after this draft was frozen."
        self.run.write_text(json.dumps(run))
        args = Namespace(cohort=self.cohort, run=self.run, out=self.packet, seed=24)
        with self.assertRaisesRegex(ValueError, "trace was altered"):
            packet(args)
        self.case["reference"] = "A changed reference."
        self.cohort.write_text(
            json.dumps({"origin": "synthetic", "cases": [self.case]})
        )
        with self.assertRaisesRegex(ValueError, "different frozen cohort"):
            packet(args)

    def test_approved_export_freezes_actual_edited_copy_and_original_pack(self):
        workspace = self.root / "approved"
        workspace.mkdir()
        desk = Desk(workspace, mode="workspace")
        account = import_snapshot(
            desk,
            self.case["records"],
            self.case["org"],
            self.case["contact"],
            self.case["email"],
        )
        desk.action("session", {"active": True})
        desk.action("request", {"account": account, "prompt": self.case["prompt"]})
        while desk.tick():
            pass
        ready = desk.state()["jobs"][0]
        self.assertEqual(ready["stage"], "ready", ready.get("issue"))
        edited = ready["body"].replace("\n\n", "\n\n\n", 1)
        self.assertNotEqual(edited, ready["body"])
        desk.action(
            "edit", {"id": ready["id"], "revision": ready["revision"], "body": edited}
        )
        while desk.tick():
            pass
        ready = desk.state()["jobs"][0]
        self.assertEqual(ready["stage"], "ready", ready.get("issue"))
        desk.sync_workspace(True)
        ready = desk.state()["jobs"][0]
        approved = desk.action(
            "approve",
            {"id": ready["id"], "revision": ready["revision"], "acknowledged": True},
        )["jobs"][0]
        self.assertEqual(approved["stage"], "approved")

        with desk.tx(write=True) as db:
            # A later source revision and an old approved row without evidence
            # cannot silently replace or expand the captured original pack.
            db.execute(
                "insert into jobs values (?,?,?,?,?,?,?)",
                (
                    "no-pack",
                    None,
                    account,
                    "brief",
                    "approved",
                    "2026-01-01",
                    json.dumps(
                        {
                            "legacy": False,
                            "profile": {"org": "Other org"},
                        }
                    ),
                ),
            )
            real = json.loads(desk.job(db, approved["id"])["data"])
            crossed = {
                **real,
                "pack": [
                    {**real["pack"][0], "account": "another-account", "accounts": []}
                ],
            }
            wrong_recipient = {
                **real,
                "approved_output": {"to": "different@example.org"},
            }
            for identity, kind, data in (
                ("cross-account", "brief", crossed),
                ("unknown-recipient", "email", wrong_recipient),
            ):
                db.execute(
                    "insert into jobs values (?,?,?,?,?,?,?)",
                    (
                        identity,
                        None,
                        account,
                        kind,
                        "approved",
                        "2026-01-01",
                        json.dumps(data),
                    ),
                )
            db.execute("delete from records")
            first = save_workspace_cohort(db, workspace / "vault")
            again = save_workspace_cohort(db, workspace / "vault")
        captured = workspace / "vault" / first["note_path"]
        self.assertEqual(stat.S_IMODE(captured.stat().st_mode), 0o600)
        self.assertEqual(first["sha256"], again["sha256"])
        self.assertNotEqual(first["filename"], again["filename"])
        self.assertEqual((first["captured"], first["skipped"]), (1, 3))
        self.assertEqual(
            first["reasons"],
            {
                "missing_source_pack": 1,
                "unsafe_or_incomplete_replay": 1,
                "unconfirmed_recipient": 1,
            },
        )
        cohort = load_cohort(captured)
        self.assertEqual(cohort["origin"], "approved_workspace")
        case = cohort["cases"][0]
        self.assertEqual(
            (case["account"], case["contact"], case["kind"]),
            (account, "Sam Patel", "brief"),
        )
        self.assertEqual(case["records"], ready["pack"])
        self.assertEqual(case["reference"], edited)
        self.assertEqual(case["task_prompt"], self.case["prompt"])

        with patch.object(
            socket.socket, "connect", side_effect=AssertionError("outbound socket")
        ):
            self.assertEqual(capture(Namespace(workspace=workspace)), 0)
        self.assertEqual(
            generate(
                Namespace(
                    cohort=captured,
                    run=self.run,
                    config=None,
                    scratch=self.root,
                    writer="recorded",
                )
            ),
            0,
        )
        run = json.loads(self.run.read_text())
        row = run["rows"][0]
        self.assertEqual(run["scope"], "captured_pack")
        self.assertTrue(row["offline_completed"])
        self.assertIn(
            "captured approval pack", [step["stage"] for step in row["trace"]]
        )
        self.assertNotIn("retriever", [step["stage"] for step in row["trace"]])
        packet(Namespace(cohort=captured, run=self.run, out=self.packet, seed=1))
        for hidden in ("reference", "approved_at", "source_id", "account"):
            self.assertNotIn(hidden, json.loads(self.packet.read_text())[0])

    def test_workspace_capture_refuses_demo_or_empty_cohorts(self):
        for mode, message in (
            ("demo", "personal Fieldwork workspace"),
            ("workspace", "No approved jobs"),
        ):
            with self.subTest(mode=mode):
                directory = self.root / mode
                directory.mkdir()
                desk = Desk(directory, mode=mode)
                with desk.tx() as db, self.assertRaisesRegex(ValueError, message):
                    save_workspace_cohort(db, directory / "vault")
                self.assertFalse(
                    (directory / "vault" / "_system" / "evaluations").exists()
                )
