import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from golden_eval import run_case
from judgments import evidence_from, verify_lines
from narrative_prose import STATUSES, compose, verify_existing

MODEL = "ollama:gemma4:26b"


def mail(body):
    return {
        "id": "exchange",
        "title": "Materials for the workshop",
        "source": "Gmail",
        "authority": "provider",
        "folder": "email",
        "person": "Mina Abbott",
        "email": "mina@beacon-cooperative.example",
        "body": body,
    }


class SourceAttributionTests(unittest.TestCase):
    def test_partner_workspace_keeps_the_speaker_separate_from_the_contact(self):
        case = {
            "kind": "partner_brief",
            "prompt": "Write a partner brief I can share with Mina. Include what each partner plans to bring to the accessibility workshop.",
            "org": "Beacon Cooperative",
            "contact": "Mina Abbott",
            "email": "mina@beacon-cooperative.example",
            "records": [
                mail(
                    "Mina Abbott: Beacon Cooperative will bring the large-print labels. "
                    "Lyle Carson (Lyle): We will bring the two site maps for the workshop."
                ),
                {
                    "source": "Google Calendar",
                    "title": "Accessibility workshop",
                    "body": "The accessibility workshop starts at 2 PM Central on Friday.",
                },
                {
                    "source": "Notion",
                    "title": "Workshop policy",
                    "body": "The workshop covers wayfinding and readable labels only.",
                },
            ],
        }
        with TemporaryDirectory() as folder:
            result = run_case(
                case,
                scratch=Path(folder),
                config={"voice": {"signature": "Lyle"}},
                writer="recorded",
            )
        self.assertEqual(result["stage"], "ready", result)
        self.assertTrue(result["offline_completed"])
        self.assertIn(
            "Beacon Cooperative will bring the large-print labels.", result["body"]
        )
        self.assertIn(
            "Lyle Carson reported: “We will bring the two site maps for the workshop.”",
            result["body"],
        )
        self.assertNotIn("Mina Abbott reported: “Lyle", result["body"])

    def test_inline_department_and_message_headers_preserve_utterance_owners(self):
        pack = [
            mail(
                "From: Lyle Carson <lyle@example.test>\nTo: Mina Abbott <mina@example.test>\n"
                "Date: 2026-11-18\n\nI will bring the printed sample cards.\n\n"
                "> Mina Abbott: I will order 400 plastic sleeves.\n\n"
                "---\n\nFrom: mina@beacon-cooperative.example\nSubject: Cue cards\n\n"
                "I will prepare the workshop clue cards. Tori Vaughn, Enablement: I will check the enrollment terms.\n\n"
                "---\n\nI will switch the vendor for this work."
            )
        ]
        facts = evidence_from(pack)
        self.assertEqual(
            [(fact.owner, fact.owner_role, fact.text) for fact in facts],
            [
                ("Lyle Carson", "", "I will bring the printed sample cards."),
                ("Mina Abbott", "", "I will prepare the workshop clue cards."),
                ("Tori Vaughn", "Enablement", "I will check the enrollment terms."),
            ],
        )
        bad = "Mina Abbott reported: “I will bring the printed sample cards.” [[exchange]]"
        self.assertTrue(verify_lines(bad, pack, "partner_brief", set(), set())[0])

    def test_generated_and_fixed_copy_cannot_move_reporting_or_group_ownership(self):
        scope = {"title": "Partner brief", "sections": ("Next step",)}
        evidence = [
            mail(
                "Lyle Carson (Lyle): We will bring Mina Abbott the site maps for Friday."
            ),
            {
                "id": "controls",
                "body": "The workshop requires clear labels on the printed wayfinding cards.",
            },
        ]
        good = "Lyle Carson reported: “We will bring Mina Abbott the site maps for Friday.”"
        before = (
            f"# Partner brief\n\n## Next step\n\n{good} [[exchange]]\n\n"
            "The workshop requires clear labels on the printed wayfinding cards. [[controls]]"
        )
        altered = {
            "Mina Abbott reported: “Lyle Carson will bring the site maps for Friday.”": "changed the named reporting speaker",
            "Lyle Carson will bring Mina Abbott the site maps for Friday.": "rewrote a quotation with unbound group or recipient pronouns",
        }

        for bad, expected in altered.items():
            with self.subTest(rewrite=bad):
                calls = []

                def call(
                    role,
                    instruction,
                    state,
                    timeout,
                    tokens,
                    schema,
                    *,
                    bad=bad,
                    calls=calls,
                ):
                    calls.append((role, [row["id"] for row in state["rows"]]))
                    if role == "verifier":
                        rows = [
                            {"id": row["id"], **dict.fromkeys(STATUSES, True)}
                            for row in state["rows"]
                        ]
                    else:
                        rows = [
                            {"id": 1, "sentence": bad, "join_previous": False},
                            {
                                "id": 2,
                                "sentence": "The printed wayfinding cards require clear labels for the workshop.",
                                "join_previous": False,
                            },
                        ]
                    return json.dumps({"rows": rows})

                options = {
                    "evidence": evidence,
                    "shape": scope,
                    "audience": "partner",
                    "model": MODEL,
                    "deadline": monotonic() + 5,
                    "style": {"max_sentence_words": 25},
                    "kind": "partner_brief",
                }
                body, receipt = compose(
                    call, current=before, request="Write a partner brief.", **options
                )
                self.assertIn(good, body)
                self.assertNotIn(bad, body)
                self.assertEqual(calls, [("writer", [1, 2]), ("verifier", [2])])
                self.assertIn({"id": 1, "reason": expected}, receipt["rejections"])
                with self.assertRaisesRegex(ValueError, expected):
                    verify_existing(
                        self.fail,
                        current=before.replace(good, bad),
                        previous=before,
                        receipt=None,
                        **options,
                    )


if __name__ == "__main__":
    unittest.main()
