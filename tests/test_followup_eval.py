"""Regression checks for the offline draft-quality evaluator."""

import argparse
import io
import json
import socket
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from evaluation import email_edit_count, word_edits
from followup_eval import (
    fingerprint,
    generate,
    load_cases,
    load_edits,
    only_model_socket,
    packet,
    reader_summary,
    score,
    validate_run,
    visible_case,
)

CASE = {
    "id": "hardware",
    "org": "Maple Finish",
    "contact": "Nadia Parks",
    "email": "nadia@maple.example",
    "prompt": "Write a follow-up email to Nadia Parks about the polishing pilot.",
    "records": [
        {
            "source": "Meeting transcripts",
            "title": "Polishing pilot conversation",
            "body": "Nadia Parks: The polishing pilot covers two workbenches. I will inspect the first returned sample.",
            "leak": "not a normal source field",
        },
        {
            "source": "HubSpot",
            "title": "Polishing pilot",
            "body": "Nadia Parks runs the finishing shop at Maple Finish.",
        },
    ],
    "must_cover": ["Two workbenches"],
    "must_avoid": ["Pilot covers the entire site"],
    "reference": "Hi Nadia,\n\nThe polishing pilot covers two workbenches. You will inspect the first returned sample.\n\nThanks,\nAlex",
}


class WordEdits(unittest.TestCase):
    def test_mlx_and_gguf_must_be_installed_without_a_remote_model(self):
        from local_writer import installed_local_model

        local = {"size": 200, "details": {"format": "safetensors", "runner": "mlx"}}
        self.assertTrue(installed_local_model(local))
        self.assertTrue(installed_local_model({**local, "details": {"format": "gguf"}}))
        for update in (
            {"remote_model": "hosted"},
            {"remote_host": "example.org"},
            {"size": 0},
            {"details": {"format": "safetensors"}},
        ):
            self.assertFalse(installed_local_model({**local, **update}))

    def test_counts_exact_operations_on_visible_body(self):
        self.assertEqual(
            word_edits("One blue orange sample", "One pink sample later"),
            {
                "distance": 3,
                "draft_words": 4,
                "edited_words": 4,
                "substitutions": 3,
                "insertions": 0,
                "deletions": 0,
            },
        )
        self.assertEqual(
            email_edit_count("Yes, we’ll go. [[src]]", "yes we'll go"), (0, 3)
        )
        self.assertEqual(word_edits("", "send one")["insertions"], 2)
        self.assertEqual(word_edits("send one", "")["deletions"], 2)

    def test_gate_is_strict_and_keeps_rejections_in_denominator(self):
        draft = "one two three four five"
        perfect = word_edits(draft, draft)
        exactly_one_fifth = word_edits(draft, "one two three four seven")
        outcomes = [
            {"decision": "accept", "edit": {**perfect, "rate": 0.0}},
            {"decision": "accept", "edit": {**exactly_one_fifth, "rate": 0.20}},
        ]
        result = reader_summary(outcomes, 2)
        self.assertEqual(result["under_20_percent"], 1)
        self.assertFalse(result["passed"])
        self.assertFalse(
            reader_summary([{"decision": "reject", "edit": None}], 1)["passed"]
        )


class EvaluationFlow(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.args = argparse.Namespace(
            cases=self.root / "cases.json",
            run=self.root / "run.json",
            writer="recorded",
            model=None,
            budget_seconds=None,
            allow_loopback=False,
            resume=False,
            seed=8,
            out=self.root / "blind.json",
            legacy=True,
            edits=[],
        )
        self.args.cases.write_text(json.dumps([CASE]), encoding="utf-8")

    def test_public_desktop_workflow_and_independent_review_artifact(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(generate(self.args), 0)
        run = json.loads(self.args.run.read_bytes())
        draft = run["drafts"][0]
        self.assertTrue(draft["offline_completed"])
        self.assertEqual(draft["stage"], "ready")
        self.assertNotIn("[[", draft["body"])
        self.assertNotIn("## Sources", draft["body"])
        self.assertNotIn(str(CASE["must_avoid"]), str(run))
        self.assertEqual(run["input_sha256"], fingerprint([visible_case(CASE)]))
        self.assertIsNone(visible_case(CASE)["records"][0].get("leak"))
        self.args.resume = True
        with redirect_stdout(io.StringIO()):
            self.assertEqual(generate(self.args), 0)
        self.assertEqual(json.loads(self.args.run.read_bytes()), run)

        self.assertEqual(packet(self.args), 0)
        row = json.loads(self.args.out.read_bytes())[0]
        self.assertNotIn("reference", row)
        self.assertNotIn("trace", row)
        self.assertNotIn("must_cover", row)
        self.assertNotEqual(row["id"], CASE["id"])
        self.assertEqual(row["draft_body"], draft["body"])

        self.args.out = self.root / "unmeasured.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(score(self.args), 0)
        report = json.loads(self.args.out.read_bytes())
        self.assertEqual(report["gate"], "unmeasured")
        self.assertIn("legacy_raw_sequence_difference", report["cases"][0])

        self.args.edits = [self.root / "edit.json"]
        self.args.edits[0].write_text(
            json.dumps(
                [
                    {
                        "id": row["id"],
                        "decision": "accept",
                        "edited_body": row["draft_body"],
                    }
                ]
            ),
            encoding="utf-8",
        )
        self.args.out = self.root / "accepted.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(score(self.args), 0)
        self.assertEqual(json.loads(self.args.out.read_bytes())["gate"], "pass")

        self.args.edits[0].write_text(
            json.dumps(
                [
                    {
                        "id": row["id"],
                        "decision": "reject",
                        "blocking_issues": ["Unresolved actionable uncertainty."],
                    }
                ]
            ),
            encoding="utf-8",
        )
        self.args.out = self.root / "rejected.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(score(self.args), 1)
        report = json.loads(self.args.out.read_bytes())
        self.assertEqual(report["gate"], "fail")
        self.assertEqual(report["independent_review"][0]["rejected"], 1)

        run["drafts"][0]["body"] += "Tampered draft."
        with self.assertRaisesRegex(ValueError, "altered"):
            validate_run(run, load_cases(self.args.cases))

    def test_rejects_unknown_ids_and_post_generation_reference_change(self):
        filename = self.root / "reader.json"
        filename.write_text('[{"id":"unknown","decision":"reject"}]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown"):
            load_edits(filename, {"expected"})
        with redirect_stdout(io.StringIO()):
            generate(self.args)
        self.args.cases.write_text(
            json.dumps([{**CASE, "reference": "After-the-fact reference"}]),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            score(self.args)

    def test_denies_dns_outbound_tcp_and_datagrams(self):
        with only_model_socket(False):
            with self.assertRaises(PermissionError):
                socket.getaddrinfo("example.test", 443)
            with socket.socket() as sock, self.assertRaises(PermissionError):
                sock.connect(("127.0.0.1", 11434))
        with only_model_socket(True):
            with socket.socket() as sock, self.assertRaises(PermissionError):
                sock.connect_ex(("192.0.2.1", 11434))
            with (
                socket.socket(type=socket.SOCK_DGRAM) as sock,
                self.assertRaises(PermissionError),
            ):
                sock.sendto(b"blocked", ("192.0.2.1", 53))


if __name__ == "__main__":
    unittest.main()
