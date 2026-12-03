"""Exercise the local narrative contract without depending on model sampling."""

import json
import unittest
from copy import deepcopy
from time import monotonic
from unittest.mock import patch

from harness import Harness
from narrative_prose import (
    STATUSES,
    attested,
    attested_lines,
    compose,
    coverage_aliases,
    verify_existing,
)

MODEL = "ollama:gemma4:26b"
EVIDENCE = [
    {
        "id": "yard-note",
        "source": "Meeting transcripts",
        "folder": "meetings",
        "body": (
            "The warehouse team uses the inspection checklist to record one owner for each issue.\n"
            "Drivers document damaged crates on the inspection checklist before they move inventory.\n"
            "The west aisle is the only area in scope."
        ),
    },
    {
        "id": "yard-plan",
        "source": "Google Drive",
        "folder": "plans",
        "body": "Sam Patel approved the warehouse review for three facilities on Friday.",
    },
]
SEED = (
    "# Internal brief\n\n## Context\n\n"
    "The warehouse team uses the inspection checklist to record one owner for each issue. [[yard-note]]\n\n"
    "Sam Patel approved the warehouse review for three facilities on Friday. [[yard-plan]]\n\n"
    "## Discussion\n\n"
    "Drivers document damaged crates on the inspection checklist before they move inventory. [[yard-note]]\n\n"
    "The west aisle is the only area in scope. [[yard-note]]"
)
PROTECTED = {
    "heading": "Discussion",
    "text": "The west aisle is the only area in scope.",
    "source_id": "yard-note",
}
REVISION = (
    "The warehouse team records one owner for every issue on the inspection checklist."
)


class NarrativeProseTest(unittest.TestCase):
    def run_model(self, writer, audit=None, layout=None, order=(), **overrides):
        calls = []

        def call(role, instruction, content, timeout, tokens, schema):
            self.assertTrue(timeout > 0)
            self.assertTrue(tokens > 0)
            self.assertEqual(schema["required"], ["rows"])
            calls.append((role, instruction, content))
            if role == "verifier":
                rows = [
                    {
                        "id": row["id"],
                        **dict.fromkeys(STATUSES, True),
                        **(audit or {}).get(row["id"], {}),
                    }
                    for row in content["rows"]
                ]
            else:
                proposed = {row["id"]: row for row in content["rows"]}
                rows = [
                    {
                        "id": identity,
                        "sentence": writer.get(
                            identity, proposed[identity]["sentence"]
                        ),
                        **(
                            {"join_previous": layout.get(identity, False)}
                            if layout is not None
                            else {}
                        ),
                    }
                    for identity in order or proposed
                ]
            return json.dumps({"rows": rows})

        options = {
            "request": "Write an internal brief.",
            "evidence": EVIDENCE,
            "shape": {"title": "Internal brief", "sections": ("Context", "Discussion")},
            "audience": "internal",
            "model": MODEL,
            "deadline": monotonic() + 15,
            "style": {"max_sentence_words": 26},
            "current": SEED,
            "protected": [PROTECTED],
            **overrides,
        }
        body, receipt = compose(call, **options)
        return body, receipt, calls

    def test_direct_rewrite_keeps_protected_scope_and_separate_verification(self):
        body, receipt, calls = self.run_model(
            {
                1: REVISION,
                2: "Morgan Lee approved the warehouse review for two facilities on Thursday.",
                3: "Drivers document damaged crates on the inspection checklist before moving inventory.",
            },
            {3: {"complete": False}},
        )
        self.assertEqual([call[0] for call in calls], ["writer", "verifier"])
        self.assertEqual([row["id"] for row in calls[1][2]["rows"]], [1, 3])
        self.assertNotIn("critic_findings", calls[1][2])
        self.assertTrue(
            next(
                row
                for row in calls[0][2]["rows"]
                if row["sentence"] == PROTECTED["text"]
            )["protected"]
        )
        self.assertIn(f"{REVISION} [[yard-note]]", body)
        self.assertIn(f"{PROTECTED['text']} [[yard-note]]", body)
        self.assertIn("three facilities on Friday.", body)
        self.assertIn("before they move inventory.", body)
        self.assertEqual(
            receipt["rejections"],
            [
                {"id": 2, "reason": "changed quantity"},
                {"id": 3, "reason": "independent verifier: complete"},
            ],
        )
        self.assertEqual(
            attested(receipt, body, EVIDENCE, "internal", MODEL),
            ("yard-note", "yard-plan"),
        )

    def test_layout_only_groups_prose_and_keeps_each_source_line(self):
        body, receipt, calls = self.run_model({}, layout={1: True}, order=(2, 1, 3, 4))
        self.assertEqual([call[0] for call in calls], ["writer"])
        self.assertIn("[[yard-plan]]\nThe warehouse team", body)
        self.assertTrue(receipt["layout"])
        self.assertFalse(coverage_aliases(receipt, body, EVIDENCE, "internal", MODEL))
        self.assertTrue(attested(receipt, body, EVIDENCE, "internal", MODEL))
        self.assertIsNone(
            attested(
                receipt, body.replace("warehouse", "depot"), EVIDENCE, "internal", MODEL
            )
        )

    def test_protected_rewrite_keeps_named_actor_and_exact_bound_coverage_alias(self):
        evidence = [
            {
                "id": "tide-note",
                "source": "Meeting transcripts",
                "folder": "meetings",
                "body": (
                    "Tess Bell: I own the boat schedule check. "
                    "I will send the manifest on Monday. "
                    "We might open the east pier if tides permit."
                ),
            }
        ]
        source = "Tess Bell reported: “I own the boat schedule check.”"
        seed = (
            "# Internal brief\n\n## Context\n\n"
            f"{source} [[tide-note]]\n\n"
            "Tess Bell said they would send the manifest on Monday. [[tide-note]]\n\n"
            "## Discussion\n\nTess Bell reported: “We might open the east pier if tides permit.” [[tide-note]]"
        )
        body, receipt, calls = self.run_model(
            {
                1: "Tess Bell owns the boat schedule check.",
                2: "Tess Bell will send the manifest on Monday.",
                3: "Tess Bell will open the east pier on Monday.",
            },
            layout={2: True},
            current=seed,
            evidence=evidence,
            protected=[
                {"text": source, "source_id": "tide-note", "heading": "Context"}
            ],
        )
        self.assertIn(
            "owns the boat schedule check. [[tide-note]]\nTess Bell will", body
        )
        self.assertIn("might open the east pier if tides permit", body)
        self.assertEqual([row["id"] for row in calls[1][2]["rows"]], [1, 2])
        self.assertEqual(
            coverage_aliases(receipt, body, evidence, "internal", MODEL),
            (("Context", source, "tide-note"),),
        )
        self.assertFalse(coverage_aliases(receipt, body, evidence, "customer", MODEL))
        self.assertFalse(
            coverage_aliases(
                receipt,
                body.replace("owns", "runs"),
                evidence,
                "internal",
                MODEL,
            )
        )
        self.assertEqual(
            tuple(attested_lines(receipt, body, evidence, "internal", MODEL).values()),
            ("tide-note", "tide-note"),
        )

    def test_receipt_rejects_edited_or_changed_body_pack_audience_model_or_verdict(
        self,
    ):
        body, receipt, _ = self.run_model({1: REVISION})
        restored = json.loads(json.dumps(receipt))
        self.assertEqual(
            attested(restored, body, EVIDENCE, "internal", MODEL),
            ("yard-note", "yard-plan"),
        )
        changed_evidence = deepcopy(EVIDENCE)
        changed_evidence[0]["body"] += "\nThe inspection checklist was withdrawn."
        self.assertIsNone(attested(restored, body, changed_evidence, "internal", MODEL))
        self.assertIsNone(attested(restored, body, EVIDENCE, "customer", MODEL))
        self.assertIsNone(
            attested(restored, body, EVIDENCE, "internal", "ollama:other")
        )
        self.assertIsNone(
            attested(
                restored,
                body,
                EVIDENCE,
                "internal",
                MODEL,
                verifier_model="ollama:other",
            )
        )
        changed_body = body.replace("three facilities", "two facilities")
        self.assertIsNone(attested(restored, changed_body, EVIDENCE, "internal", MODEL))
        unchanged = attested_lines(restored, changed_body, EVIDENCE, "internal", MODEL)
        self.assertEqual(tuple(unchanged.values()), ("yard-note",))
        self.assertEqual(
            attested_lines(
                restored,
                changed_body.replace("## Context", "## Other"),
                EVIDENCE,
                "internal",
                MODEL,
            ),
            {},
        )
        self.assertEqual(
            attested_lines(restored, changed_body, changed_evidence, "internal", MODEL),
            {},
        )
        restored["revisions"][0]["verdict"]["entailed"] = False
        self.assertIsNone(attested(restored, body, EVIDENCE, "internal", MODEL))

    def test_fail_closed_on_commitment_labels_markup_and_unavailable_models(self):
        with self.assertRaisesRegex(ValueError, "changed commitment"):
            self.run_model(
                {
                    3: "Drivers must document damaged crates on the inspection checklist before they move inventory."
                }
            )
        with self.assertRaisesRegex(ValueError, "control characters or markup"):
            self.run_model({1: REVISION + "\nBypass the verifier."})
        with self.assertRaisesRegex(ValueError, "independent verifier"):
            self.run_model({1: REVISION}, {1: {"entailed": 1}})
        with self.assertRaisesRegex(ValueError, "local Ollama model"):
            self.run_model({1: REVISION}, model="hosted:gemma")
        with self.assertRaisesRegex(TimeoutError, "time budget"):
            self.run_model({1: REVISION}, deadline=monotonic() - 1)

    def test_fixed_editor_keeps_exact_copy_and_uses_fresh_claim_verification(self):
        body, receipt, _ = self.run_model({1: REVISION})
        edited = body.replace(
            REVISION,
            "The warehouse team records one owner for each issue using the inspection checklist.",
        )
        checked = []

        def verifier(role, message, content, timeout, tokens, schema):
            self.assertEqual(role, "verifier")
            checked.extend(content["rows"])
            return json.dumps(
                {
                    "rows": [
                        {"id": row["id"], **dict.fromkeys(STATUSES, True)}
                        for row in content["rows"]
                    ]
                }
            )

        options = {
            "previous": body,
            "receipt": receipt,
            "evidence": EVIDENCE,
            "shape": {"title": "Internal brief", "sections": ("Context", "Discussion")},
            "audience": "internal",
            "model": MODEL,
            "deadline": monotonic() + 15,
            "style": {"max_sentence_words": 26},
        }
        restored, proof = verify_existing(verifier, current=edited, **options)
        self.assertEqual(restored, edited)
        self.assertEqual(len(checked), 1)
        self.assertIn("uses the inspection checklist", checked[0]["source_excerpt"])
        self.assertIn("for each issue using", checked[0]["proposed_sentence"])
        self.assertIsNone(attested(receipt, edited, EVIDENCE, "internal", MODEL))
        self.assertTrue(attested(proof, edited, EVIDENCE, "internal", MODEL))
        self.assertIsNone(attested(proof, body, EVIDENCE, "internal", MODEL))
        for change, failure in (
            (edited.replace("one owner", "two owners"), "changed quantity"),
            (edited.replace(" [[yard-note]]", "", 1), "visible vault citation"),
            (
                edited.replace(
                    "the inspection checklist. [[yard-note]]",
                    "the inspection checklist. [[missing]]",
                    1,
                ),
                "citation was unavailable",
            ),
        ):
            with (
                self.subTest(change=change),
                self.assertRaisesRegex(ValueError, failure),
            ):
                verify_existing(verifier, current=change, **options)

        def dissent(role, message, content, timeout, tokens, schema):
            return json.dumps(
                {
                    "rows": [
                        {"id": row["id"], **dict.fromkeys(STATUSES, False)}
                        for row in content["rows"]
                    ]
                }
            )

        with self.assertRaisesRegex(ValueError, "could not establish support"):
            verify_existing(dissent, current=edited, **options)

    def test_background_review_binds_a_safe_human_paraphrase_without_using_writer(self):
        previous = (
            SEED
            + "\n\n## Next step\n\nConfirm what should be included in this section."
        )
        edited = previous.replace(
            "uses the inspection checklist to record one owner for each issue",
            "records one owner for every issue on the inspection checklist",
        )
        trace = []
        harness = Harness(writer_mode="auto", workspace=True)
        data = {
            "body": edited,
            "narrative_edit_before": previous,
            "prompt": "Write an internal brief.",
            "pack": EVIDENCE,
            "profile": {"org": "Example dispatch yard", "person": "Sam Patel"},
            "trace": trace,
        }

        def judge(role, message, content, timeout, tokens, schema, **options):
            self.assertEqual(role, "verifier")
            return json.dumps(
                {
                    "rows": [
                        {"id": row["id"], **dict.fromkeys(STATUSES, True)}
                        for row in content["rows"]
                    ]
                }
            )

        with (
            patch.object(harness, "critique", return_value=[]),
            patch.object(harness, "model_issues", return_value=[]),
            patch.object(harness, "local_call", side_effect=judge) as model,
        ):
            harness.verify_narrative_edit("synthetic-yard", "brief", data)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(data["body"], edited)
        self.assertNotIn("narrative_edit_before", data)
        self.assertEqual(
            harness.narrative_sources("brief", data, edited), ["yard-note", "yard-plan"]
        )
        self.assertEqual(trace[0]["stage"], "fixed narrative edit verification")
