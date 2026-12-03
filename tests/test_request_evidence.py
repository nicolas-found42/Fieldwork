import json
import unittest
from unittest.mock import patch

from harness import Harness
from judgments import confirmed_task, task_evidence, verify_lines
from outputs import task_items


class RequestEvidenceTests(unittest.TestCase):
    def test_partner_brief_keeps_the_meetings_open_choice_alongside_its_gate(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        purpose = "The planning session will decide which archive to inspect and whom to invite."
        gate = (
            "Both councils must approve access in writing before the inspection begins."
        )
        data = {
            "prompt": "Prepare a partner brief for the regional archivists before their planning session.",
            "pack": [
                {
                    "id": "agenda",
                    "source": "Google Drive",
                    "folder": "plans",
                    "body": (
                        f"{purpose} {gate} "
                        "The last workshop decided who kept the paper keys. "
                        "Each council will bring its accession list."
                    ),
                },
            ],
        }
        requirements = harness.coverage_plan("archive", "partner_brief", data)
        decisions = [
            row for row in requirements if row["category"] == "partner decision"
        ]
        self.assertEqual(
            [(row["heading"], row["text"], row["source_id"]) for row in decisions],
            [("Partner discussion", purpose, "agenda")],
        )
        draft = harness.draft("archive", "partner_brief", data)
        discussion = draft.split("## Partner discussion")[1].split("## Next step")[0]
        self.assertIn(purpose, discussion)
        self.assertIn(gate, discussion)
        self.assertTrue(
            harness.coverage_findings(
                "archive",
                "partner_brief",
                data,
                draft.replace(f"{purpose} [[agenda]]", ""),
            )
        )
        harness.verify("archive", "partner_brief", {**data, "body": draft})

    def test_brief_reviewers_receive_the_full_decision_prerequisites(self):
        harness = Harness(writer_mode="auto", workspace=True)
        data = {
            "prompt": "Draft the internal decision brief on the practice trial.",
            "body": "A later pilot requires both checks. [[policy]]",
            "pack": [
                {
                    "id": "policy",
                    "source": "Google Drive",
                    "folder": "docs",
                    "body": "Nora Ward: At the August 10 review, I may decide whether to approve "
                    "a limited trial with actual orders, but only after I receive Sam's "
                    "error log and Jo's written confirmation that the scanner screen hides "
                    "delivery addresses.",
                }
            ],
        }
        with patch.object(harness, "decide", return_value={"findings": []}) as critics:
            harness.workspace_critics("brief", data, None, 15, {})
        with patch.object(harness, "decide", return_value={"issues": []}) as verifier:
            harness.model_issues("verifier", "brief", data, 3, {})
        payloads = [
            call.args[2]
            for call in critics.call_args_list
            if "evidence" in call.args[2]
        ]
        self.assertEqual(len(payloads), 2)
        for payload in [*payloads, verifier.call_args.args[2]]:
            self.assertTrue(
                any(
                    fact["source_id"] == "policy"
                    and "Sam's error log and Jo's written confirmation" in fact["text"]
                    for fact in payload["evidence"]
                )
            )

    def test_email_verifier_receives_cited_unsigned_request_with_no_speaker(self):
        harness = Harness(writer_mode="auto", workspace=True)
        data = {
            "prompt": "Write a follow-up about the map export.",
            "body": "Your note requested a GeoJSON file. [[reply]]",
            "profile": {"person": "Kai Hart", "org": "Larch Museum"},
            "pack": [
                {
                    "id": "reply",
                    "source": "Gmail",
                    "folder": "email",
                    "body": "Please provide the map export as GeoJSON.",
                },
                {
                    "id": "other",
                    "source": "Gmail",
                    "folder": "email",
                    "body": "Please provide the map export as KML.",
                },
            ],
        }
        with patch.object(harness, "decide", return_value={"issues": []}) as decide:
            harness.model_issues("verifier", "email", data, 3, {})
        payload = decide.call_args.args[2]
        self.assertEqual(
            payload["unsigned_correspondence"],
            [
                {
                    "source_id": "reply",
                    "text": "Please provide the map export as GeoJSON.",
                    "speaker": None,
                }
            ],
        )

    def test_partner_brief_keeps_exception_and_limit_to_this_decision(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Create a partner brief for the terminology workshop.",
            "pack": [
                {
                    "id": "rules",
                    "folder": "docs",
                    "body": "One editor cannot approve both handbooks unless the board confirms that authority. "
                    "The workshop does not authorize distribution. The release date remains undecided.",
                },
            ],
        }
        body = harness.draft("museum", "partner_brief", data)
        for expected in (
            "unless the board",
            "does not authorize distribution",
            "date remains undecided",
        ):
            self.assertIn(expected, body)
        self.assertEqual(
            harness.coverage_findings("museum", "partner_brief", data, body), []
        )

    def test_crm_handoff_preserves_authority_dependency_and_scheduling(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Leave the next rep a CRM note about the archive review.",
            "pack": [
                {
                    "id": "deal",
                    "folder": "deals",
                    "body": "Current stage: compliance review. The council approved evaluating the archive service. "
                    "Security approval remains pending. No launch date was set.",
                },
                {
                    "id": "call",
                    "folder": "meetings",
                    "source": "Meeting transcripts",
                    "body": "Lin Wu, Operations: I own the record retention answer. "
                    "I will check the contracts with counsel.\n"
                    "Kai West: The main question is whether staff can retain the inspection records. "
                    "We will wait for counsel before booking the installation.",
                },
                {
                    "id": "old",
                    "title": "Withdrawn schedule",
                    "folder": "docs",
                    "body": "Security approval remains open. No installation date was booked.",
                },
            ],
        }
        data["body"] = harness.draft("archives", "crm_note", data)
        for text in (
            "approved evaluating",
            "approval remains pending",
            "Lin Wu (Operations)",
            "I own the record retention answer",
            "check the contracts with counsel",
            "staff can retain the inspection records",
            "No launch date was set",
            "wait for counsel before booking",
        ):
            self.assertIn(text, data["body"])
        self.assertNotIn("[[old]]", data["body"])
        harness.verify("archives", "crm_note", data)

    def test_outline_recovers_only_the_outer_close_after_exact_section_validation(self):
        harness = Harness(writer_mode="auto", workspace=True)
        data = {
            "prompt": "Create a three-slide sales deck on the chamber test.",
            "pack": [
                {
                    "id": "chamber",
                    "folder": "docs",
                    "body": (
                        "Clerks miss the badge number under the current process.\n"
                        "The trial uses one quarantined chamber.\n"
                        "Approval is required before the trial can start."
                    ),
                }
            ],
        }
        headings = harness.sections("deck", data)
        options = {
            entry["text"]: entry["id"]
            for entry in harness.statement_options("new-site", "deck", data)
        }
        valid = {
            "sections": {
                headings[0]: {
                    "statements": [
                        options[
                            "Clerks miss the badge number under the current process."
                        ]
                    ],
                    "speaker_note": 0,
                },
                headings[1]: {
                    "statements": [options["The trial uses one quarantined chamber."]],
                    "speaker_note": 0,
                },
                headings[2]: {
                    "statements": [
                        options["Approval is required before the trial can start."]
                    ],
                    "speaker_note": 0,
                },
            },
        }
        budget = harness.budget("deck")
        with patch.object(
            harness, "local_call", return_value=json.dumps(valid, indent=2)[:-1]
        ) as call:
            draft = harness.local_model(
                "new-site", "deck", data, budget, "writer", timeout=8
            )
        self.assertIn(
            "Clerks miss the badge number under the current process. [[chamber]]", draft
        )
        schema = call.call_args.args[5]
        self.assertEqual(schema["required"], ["sections"])
        self.assertEqual(next(iter(schema["properties"])), "essentials")
        self.assertEqual(call.call_args.args[3:5], (8, 650))
        self.assertEqual(data["trace"][0]["stage"], "outline closing brace recovered")
        self.assertNotIn("request_evidence", data)
        for invalid in (
            json.dumps(valid)[:-2],
            json.dumps(valid).replace('"speaker_note": 0', '"speaker_note": 987')[:-1],
            json.dumps({**valid, "injected": []})[:-1],
            '{"sections":{},"sections":{}}',
        ):
            with (
                self.subTest(invalid=invalid),
                patch.object(harness, "local_call", return_value=invalid),
                self.assertRaises(ValueError),
            ):
                harness.local_model(
                    "new-site", "deck", data, budget, "writer", timeout=8
                )

    def test_decision_brief_keeps_the_approval_authority_separate_from_its_proof(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Prepare a decision brief on whether to expand the after-school workshop.",
            "pack": [
                {
                    "id": "safety-check",
                    "folder": "docs",
                    "body": "We need a signed equipment inspection before requesting expansion.",
                },
                {
                    "id": "approving-office",
                    "folder": "meetings",
                    "body": "The education office must approve the satellite workshop before any expansion.",
                },
            ],
        }
        requirements = harness.coverage_plan("workshop", "brief", data)
        self.assertEqual(
            [(row["category"], row["source_id"]) for row in requirements],
            [
                ("approval evidence", "safety-check"),
                ("approval gate", "approving-office"),
            ],
        )
        draft = harness.draft("workshop", "brief", data)
        self.assertIn("signed equipment inspection", draft)
        self.assertIn("education office must approve", draft)
        harness.verify("workshop", "brief", {**data, "body": draft})

    def test_protected_selection_is_current_scoped_bounded_and_reproducible(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Prepare a partner brief about who supplies the carrier case.",
            "pack": [
                {
                    "id": "fresh",
                    "folder": "meetings",
                    "meeting_date": "2026-08-10",
                    "body": "The courier supplies the green transit case for each inspected gauge.",
                },
                {
                    "id": "stale",
                    "folder": "meetings",
                    "meeting_date": "2026-05-01",
                    "body": "The depot supplies the green transit case for each inspected gauge.",
                },
                {
                    "id": "private",
                    "folder": "docs",
                    "visibility": "internal",
                    "body": "The courier earns a private commission for each inspected gauge.",
                },
            ],
        }
        options = harness.statement_options("site", "partner_brief", data)
        chosen = [
            {"statement": row["id"], "heading": "Shared context"} for row in options
        ]
        harness.store_request_evidence("partner_brief", data, options, chosen, [])
        plan = harness.coverage_plan("site", "partner_brief", data)
        self.assertEqual(
            [r["source_id"] for r in plan if r["category"] == "requested detail"],
            ["fresh"],
        )
        self.assertTrue(
            harness.coverage_findings("site", "partner_brief", data, "# Partner brief")
        )
        data["prompt"] = "Prepare a partner brief about a different topic."
        self.assertFalse(
            any(
                r["category"] == "requested detail"
                for r in harness.coverage_plan("site", "partner_brief", data)
            )
        )

    def test_verifier_sees_keys_as_citations_separate_from_speakers(self):
        harness = Harness(writer_mode="auto", workspace=True)
        data = {
            "prompt": "Summarize this evaluation.",
            "body": "The trial uses the south berth only. [[log-9]]",
            "pack": [
                {
                    "id": "log-9",
                    "folder": "meetings",
                    "body": "Lee Carr: The trial uses the south berth only.",
                }
            ],
        }
        with patch.object(harness, "decide", return_value={"issues": []}) as decide:
            self.assertEqual(harness.model_issues("verifier", "brief", data, 5, {}), [])
        payload = decide.call_args.args[2]
        self.assertNotIn("log-9", payload["draft"])
        self.assertEqual(payload["citations"][0]["source_id"], "log-9")
        self.assertEqual(payload["evidence"][0]["owner"], "Lee Carr")

    def test_direct_task_rows_preserve_owner_date_and_other_people_after_retraction(
        self,
    ):
        pack = [
            {
                "id": "call",
                "source": "Meeting transcripts",
                "meeting_date": "2026-08-01",
                "body": "Leo Grant: I'll send the inspection sheet on Monday.\n"
                "Sara Wood: I’ll send the inspection sheet on Tuesday.\n"
                "Sam Rook: I'll prepare an annex if the lab requests one.\n"
                "Ken Daley: We will supply the inspection drum.",
            },
            {
                "id": "reply",
                "source": "Gmail",
                "modified_at": "2026-08-02T12:00:00Z",
                "body": "Leo Grant: I won’t send the inspection sheet this time.",
            },
        ]
        facts = [f for f in task_evidence(pack) if confirmed_task(f)]
        self.assertEqual([f.owner for f in facts], ["Sara Wood"])
        body = f"- {confirmed_task(facts[0])} [[call]]"
        self.assertEqual(verify_lines(body, pack, "task", set(), set()), ([], ["call"]))
        [item] = task_items(body, {"call"}, explicit=True)
        self.assertEqual(
            (item["title"], item["owner"], item["due"]),
            ("Send the inspection sheet", "Sara Wood", "Tuesday"),
        )
        self.assertTrue(
            verify_lines(
                body.replace("Sara Wood", "Leo Grant"), pack, "task", set(), set()
            )[0]
        )
