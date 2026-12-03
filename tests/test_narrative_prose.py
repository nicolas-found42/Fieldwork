"""Exercise the local narrative contract without depending on model sampling."""

import json
import unittest
from copy import deepcopy
from io import BytesIO
from time import monotonic
from unittest.mock import patch
from zipfile import ZipFile

from harness import Harness
from narrative_prose import (
    STATUSES,
    attested,
    attested_lines,
    compose,
    coverage_aliases,
    verify_existing,
)
from outputs import export_artifact, output_metadata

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
PAIR = [
    {
        "id": "form-definition",
        "folder": "docs",
        "source": "Google Drive",
        "title": "Certificate form",
        "body": "The equipment certificate is available as a printable form.",
    },
    {
        "id": "access-desk",
        "folder": "docs",
        "source": "Google Drive",
        "title": "Certificate access",
        "body": "The equipment certificate is available from the help desk.",
    },
]
PAIR_BODY = (
    "# White paper\n\n## Summary\n\n"
    "The equipment certificate is available as a printable form. [[form-definition]]\n\n"
    "The equipment certificate is available from the help desk. [[access-desk]]\n\n"
    "## Problem\n\n## Approach\n\n## Evaluation\n\n## Next steps"
)
COMBINED = "The help desk provides the printable equipment certificate."


class NarrativeProseTest(unittest.TestCase):
    def combined_prose(self, audit=None, *, pack=PAIR, body=PAIR_BODY, merged=COMBINED):
        calls = []
        state = lambda **extra: {
            "pack": pack,
            "body": body,
            "prompt": "Write a short white paper.",
            "trace": [],
            **extra,
        }
        harness = Harness(writer_mode="auto", workspace=True)
        data = state()
        protected = [
            {"heading": "Summary", "source_id": item["id"], "text": item["body"]}
            for item in pack
        ]

        def judge(role, instruction, content, timeout, tokens, schema, **options):
            calls.append((role, content))
            if role == "writer":
                self.assertEqual(content["rows"][0].get("may_combine_with"), 2)
                return json.dumps(
                    {
                        "rows": [
                            {
                                "id": 1,
                                "sentence": merged,
                                "join_previous": True,
                                "combine_with": 2,
                            },
                            {
                                "id": 2,
                                "sentence": content["rows"][1]["sentence"],
                                "join_previous": True,
                            },
                        ]
                    }
                )
            if "draft" in content:
                return json.dumps({"issues": []})
            return json.dumps(
                {
                    "rows": [
                        {
                            "id": row["id"],
                            **dict.fromkeys(STATUSES, True),
                            **(audit or {}).get(row["id"], {}),
                        }
                        for row in content["rows"]
                    ]
                }
            )

        with (
            patch.object(harness, "coverage_plan", return_value=protected),
            patch.object(harness, "local_call", side_effect=judge),
        ):
            result = harness.polish_narrative(
                "equipment", "white_paper", data, body, "writer", monotonic()
            )
            data["body"] = result
            if "narrative_review" in data:
                harness.verify("equipment", "white_paper", data)
                self.assertFalse(
                    harness.coverage_findings("equipment", "white_paper", data, result)
                )
        return result, data, calls, harness

    def test_combined_claim_has_two_independent_verdicts_and_exports_both_sources(self):
        body, data, calls, harness = self.combined_prose()
        self.assertIn(f"{COMBINED} [[form-definition]] [[access-desk]]", body)
        self.assertNotIn("available as a printable form", body)
        checked = calls[1][1]["rows"]
        self.assertEqual(
            [row["previous_sentence"] for row in checked], [i["body"] for i in PAIR]
        )
        self.assertTrue(all(i["proposed_sentence"] == COMBINED for i in checked))
        self.assertEqual(
            calls[-1][1]["citations"],
            [
                {"line": 5, "claim": COMBINED, "source_id": "form-definition"},
                {"line": 5, "claim": COMBINED, "source_id": "access-desk"},
            ],
        )
        self.assertNotIn("[[", calls[-1][1]["draft"])
        proof = json.loads(json.dumps(data["narrative_review"]))
        support = harness.narrative_sources("white_paper", data, body)
        self.assertEqual(support, ["form-definition", "access-desk"])
        # A change to either cited record invalidates the exact persisted receipt.
        drifted = deepcopy(PAIR)
        drifted[1]["body"] = "The help desk no longer provides the form."
        self.assertIsNone(attested(proof, body, drifted, "customer", MODEL))
        job = {
            "kind": "white_paper",
            "title": "Certificate",
            "body": body,
            "pack": PAIR,
        }
        job["output"] = output_metadata(
            "white_paper", {}, job["title"], body, PAIR, verified_source_ids=support
        )
        self.assertEqual(job["output"]["source_ids"], support)
        markdown = export_artifact(job, "md")[2].decode()
        self.assertIn(f"{COMBINED} [[form-definition]] [[access-desk]]", markdown)
        self.assertIn(
            "## Sources\n\n- [[form-definition]]\n- [[access-desk]]", markdown
        )
        with ZipFile(BytesIO(export_artifact(job, "docx")[2])) as archive:
            for identity in support:
                self.assertIn(identity.encode(), archive.read("docProps/custom.xml"))
        pdf = export_artifact(job, "pdf")[2]
        for identity in support:
            self.assertIn(identity.encode("utf-16-be").hex().encode(), pdf)

    def test_combination_requires_both_inputs_and_fails_closed_on_changed_citations(
        self,
    ):
        result, data, calls, _ = self.combined_prose({2: {"complete": False}})
        self.assertEqual(result, PAIR_BODY)
        self.assertNotIn("narrative_review", data)
        self.assertEqual([role for role, _ in calls], ["writer", "verifier"])
        body, data, _, _ = self.combined_prose()
        options = {
            "previous": body,
            "receipt": data["narrative_review"],
            "evidence": PAIR,
            "shape": {
                "title": "White paper",
                "sections": (
                    "Summary",
                    "Problem",
                    "Approach",
                    "Evaluation",
                    "Next steps",
                ),
            },
            "audience": "customer",
            "model": MODEL,
            "deadline": monotonic() + 10,
            "style": {"max_sentence_words": 30},
            "kind": "white_paper",
        }

        def no_model(*args):
            self.fail(
                "An ambiguous changed combination must fail before local verification."
            )

        with self.assertRaisesRegex(ValueError, "Keep both original citations"):
            verify_existing(
                no_model,
                current=body.replace("provides", "shares").replace(
                    " [[access-desk]]", ""
                ),
                **options,
            )
        revised = body.replace(
            COMBINED,
            "The printable equipment certificate is available from the help desk.",
        ).replace(
            "[[form-definition]] [[access-desk]]", "[[access-desk]] [[form-definition]]"
        )
        audited = []

        def verifier(role, instruction, content, timeout, tokens, schema):
            self.assertEqual(role, "verifier")
            audited.extend(content["rows"])
            return json.dumps(
                {
                    "rows": [
                        {"id": row["id"], **dict.fromkeys(STATUSES, True)}
                        for row in content["rows"]
                    ]
                }
            )

        exact, review = verify_existing(verifier, current=revised, **options)
        self.assertEqual(exact, revised)
        self.assertEqual(len(audited), 2)
        self.assertEqual(
            attested(review, revised, PAIR, "customer", MODEL),
            ("access-desk", "form-definition"),
        )
        self.assertEqual(
            len(coverage_aliases(review, revised, PAIR, "customer", MODEL)), 2
        )

    def test_combination_keeps_speaker_uncertainty_gate_and_deadline(self):
        first = "Rhea Stone might release the printed training cards only if Finance clears the draft."
        second = "Rhea Stone might release the printed training cards by Friday."
        pack = [
            {
                "id": "controls",
                "folder": "docs",
                "title": "Control requirements",
                "body": first,
            },
            {
                "id": "timing",
                "folder": "docs",
                "title": "Training timing",
                "body": second,
            },
        ]
        original = (
            f"# White paper\n\n## Summary\n\n{first} [[controls]]\n\n{second} [[timing]]"
            "\n\n## Problem\n\n## Approach\n\n## Evaluation\n\n## Next steps"
        )
        control = "Rhea Stone might release the printed training cards by Friday only if Finance clears the draft."
        result, _, calls, _ = self.combined_prose(
            pack=pack, body=original, merged=control
        )
        self.assertIn(f"{control} [[controls]] [[timing]]", result)
        self.assertEqual(len(calls[1][1]["rows"]), 2)
        for candidate in (
            control.replace("Rhea Stone", "Ivan Stone"),
            control.replace("might", "will"),
            control.replace(" only if Finance clears the draft", ""),
            control.replace("Friday", "Thursday"),
        ):
            with self.subTest(candidate=candidate):
                result, data, calls, _ = self.combined_prose(
                    pack=pack,
                    body=original,
                    merged=candidate,
                )
                self.assertEqual(result, original)
                self.assertNotIn("narrative_review", data)
                self.assertEqual([role for role, _ in calls], ["writer"])

    def test_combination_keeps_a_concrete_offer_differentiator_even_if_the_judge_would_miss_it(
        self,
    ):
        pack = [
            {
                "id": "printed-guide",
                "folder": "docs",
                "title": "Tour operations",
                "body": "The route map is a printed wayfinding guide for museum visitors.",
            },
            {
                "id": "front-entrance",
                "folder": "docs",
                "title": "Running the front entrance",
                "body": "The route map provides a visible wayfinding guide near the entrance.",
            },
        ]
        source = (
            "# White paper\n\n## Summary\n\n"
            f"{pack[0]['body']} [[printed-guide]]\n\n{pack[1]['body']} [[front-entrance]]"
            "\n\n## Problem\n\n## Approach\n\n## Evaluation\n\n## Next steps"
        )
        full = "The printed route map near the entrance gives museum visitors a visible wayfinding guide."
        result, _, _, _ = self.combined_prose(pack=pack, body=source, merged=full)
        self.assertIn(f"{full} [[printed-guide]] [[front-entrance]]", result)
        lost = full.replace("visible ", "")
        result, data, calls, _ = self.combined_prose(
            pack=pack, body=source, merged=lost
        )
        self.assertEqual(result, source)
        self.assertNotIn("narrative_review", data)
        self.assertEqual([role for role, _ in calls], ["writer"])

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
