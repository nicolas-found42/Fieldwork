"""Regression checks for the offline draft-quality evaluator."""

import argparse
import io
import json
import socket
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from evaluation import email_edit_count, word_edits
from followup_eval import (
    fingerprint,
    generate,
    load_audit,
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
    def test_local_model_check_shows_only_configured_and_installed_revisions(self):
        from local_writer import model_status

        model = {"size": 40, "details": {"format": "gguf"}, "digest": "installed"}
        inventory = {
            "models": [
                {**model, "name": "local:1"},
                {**model, "name": "unrelated:1"},
                {**model, "name": "remote:1", "remote_host": "example.org"},
            ]
        }
        roles = {
            "writer": "ollama:local:1",
            "editor": "ollama:local:1",
            "critic": "rules",
        }
        with patch("local_writer.local_json", return_value=inventory) as lookup:
            result = model_status(roles, {"local:1": "previous"}, "remote:1")
        self.assertEqual(lookup.call_args.args[0], "http://127.0.0.1:11434/api/tags")
        self.assertEqual(
            [model["status"] for model in result["models"]],
            ["revision_mismatch", "missing"],
        )
        self.assertEqual(result["models"][0]["roles"], ["writer", "editor"])
        with patch("local_writer.local_json", side_effect=OSError):
            self.assertFalse(model_status(roles, {}, None)["available"])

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
        self.assertEqual(result["status"], "fail")
        self.assertFalse(
            reader_summary([{"decision": "reject", "edit": None}], 1)["passed"]
        )

    def test_partial_editing_is_unmeasured_unless_approval_is_already_impossible(self):
        draft = "one two three four five"
        perfect = {**word_edits(draft, draft), "rate": 0.0}
        pending = {"decision": "missing", "edit": None}
        started = [{"decision": "accept", "edit": perfect}, *[pending] * 4]
        self.assertEqual(reader_summary(started, 5)["status"], "unmeasured")

        too_large = {
            **word_edits(draft, "changed every single token entirely"),
            "rate": 1.0,
        }
        impossible = [{"decision": "accept", "edit": too_large}, *[pending] * 4]
        metric = reader_summary(impossible, 5)
        self.assertEqual(metric["compared"], 1)
        self.assertEqual(metric["expected"], 5)
        self.assertEqual(metric["status"], "fail")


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
            audit=None,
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
        self.assertEqual(report["editorial_status"], "unmeasured")
        self.assertEqual(report["audit_status"], "unmeasured")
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
        report = json.loads(self.args.out.read_bytes())
        self.assertEqual(report["gate"], "unmeasured")
        self.assertEqual(report["editorial_status"], "unmeasured")
        self.assertTrue(report["independent_review"][0]["passed"])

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
        self.assertEqual(report["editorial_status"], "fail")
        self.assertEqual(report["audit_status"], "unmeasured")
        self.assertEqual(report["independent_review"][0]["rejected"], 1)

        run["drafts"][0]["body"] += "Tampered draft."
        with self.assertRaisesRegex(ValueError, "altered"):
            validate_run(run, load_cases(self.args.cases))

    def run_scores(self, tag):
        self.args.out = self.root / f"{tag}.json"
        with redirect_stdout(io.StringIO()):
            code = score(self.args)
        return code, json.loads(self.args.out.read_bytes())

    def recorded_case(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(generate(self.args), 0)
        run = json.loads(self.args.run.read_bytes())
        draft = run["drafts"][0]
        return run, draft

    def write_audit(self, run, rows, **overrides):
        self.args.audit = self.root / "audit.json"
        self.args.audit.write_text(
            json.dumps(
                {
                    "run_id": run["run_id"],
                    "cohort_sha256": run["cohort_sha256"],
                    "results": rows,
                    **overrides,
                }
            ),
            encoding="utf-8",
        )

    def test_clean_audit_and_two_editors_are_both_required(self):
        run, draft = self.recorded_case()
        approved = [
            {
                "id": draft["reader_id"],
                "decision": "accept",
                "edited_body": draft["body"],
            }
        ]
        self.args.edits = [self.root / "reader-A.json", self.root / "reader-B.json"]
        for path in self.args.edits:
            # Independent editors can agree exactly.
            path.write_text(json.dumps(approved), encoding="utf-8")
        code, report = self.run_scores("no-audit")
        self.assertEqual((code, report["gate"]), (0, "unmeasured"))
        self.assertEqual(
            (report["editorial_status"], report["audit_status"]), ("pass", "unmeasured")
        )
        self.assertEqual(len(report["independent_review"]), 2)
        self.assertEqual(
            report["independent_review"][0]["sha256"], fingerprint(approved)
        )

        result = {
            "reader_id": draft["reader_id"],
            "missing_required": [],
            "material_unsupported": [],
        }
        self.write_audit(run, [result])
        code, report = self.run_scores("qualified")
        self.assertEqual((code, report["gate"]), (0, "pass"))
        self.assertEqual(
            (report["editorial_status"], report["audit_status"]), ("pass", "pass")
        )
        self.assertEqual(report["cases"][0]["audit"], result)
        self.assertEqual(report["factual_audit"]["audited"], report["expected"])
        self.assertTrue(report["factual_audit"]["sha256"])

        self.args.edits.pop()
        code, report = self.run_scores("audit-and-one-editor")
        self.assertEqual((code, report["gate"]), (0, "unmeasured"))
        self.assertEqual(
            (report["editorial_status"], report["audit_status"]), ("unmeasured", "pass")
        )

    def test_absent_audit_rows_are_unmeasured_and_each_finding_fails(self):
        run, draft = self.recorded_case()
        result = {
            "reader_id": draft["reader_id"],
            "missing_required": [],
            "material_unsupported": [],
        }
        self.write_audit(run, [])
        code, report = self.run_scores("incomplete-audit")
        self.assertEqual((code, report["gate"]), (0, "unmeasured"))
        self.assertEqual(report["factual_audit"]["audited"], 0)
        self.assertEqual(report["factual_audit"]["unaudited"], 1)
        self.assertIsNone(report["cases"][0]["audit"])
        for name in ("missing_required", "material_unsupported"):
            with self.subTest(name=name):
                self.write_audit(run, [{**result, name: ["Pilot scope is wrong."]}])
                code, report = self.run_scores(name)
                self.assertEqual((code, report["gate"]), (1, "fail"))
                self.assertEqual(
                    (report["editorial_status"], report["audit_status"]),
                    ("unmeasured", "fail"),
                )
                self.assertEqual(report["factual_audit"][f"cases_with_{name}"], 1)

    def test_audit_requires_exact_bindings_and_typed_explicit_rows(self):
        run, draft = self.recorded_case()
        result = {
            "reader_id": draft["reader_id"],
            "missing_required": [],
            "material_unsupported": [],
        }
        expected = {draft["reader_id"]}
        for rows, overrides, error in (
            ([result], {"run_id": "another-run"}, "different run or cohort"),
            ([result], {"cohort_sha256": "another-cohort"}, "different run or cohort"),
            ([{**result, "reader_id": "different-draft"}], {}, "unknown or duplicate"),
            ([result, result], {}, "unknown or duplicate"),
            ([{**result, "missing_required": [" "]}], {}, "array of findings"),
            ([{**result, "material_unsupported": "no"}], {}, "array of findings"),
            ([{"reader_id": draft["reader_id"]}], {}, "both findings arrays"),
            ([{**result, "exclude": True}], {}, "both findings arrays"),
            ({"reader_id": result}, {}, "array of objects"),
        ):
            with (
                self.subTest(rows=rows, overrides=overrides),
                self.assertRaisesRegex(ValueError, error),
            ):
                self.write_audit(run, rows, **overrides)
                load_audit(self.args.audit, run, expected)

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
