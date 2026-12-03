import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from unittest.mock import patch

import followup_fallback as fallback
from desk import Desk
from followup_writer import evidence_key, source_records, verified_sources
from golden_eval import run_case
from harness import Harness
from judgments import NeedsJudgment, key


def record(key, provider, body, *, title=None, date=None):
    return {
        "id": key,
        "source_id": key,
        "source": provider,
        "title": title or key,
        "body": body,
        **({"event_date": date} if date else {}),
    }


class WorkspaceFollowupFallbackTests(unittest.TestCase):
    voice: ClassVar = {"greeting": "Hi", "closing": "Thanks,", "signature": "Taylor"}

    def test_drafting_warning_follows_the_adopted_review_copy(self):
        harness = Harness(
            workspace=True, writer_mode="local", config={"voice": self.voice}
        )
        candidate = (
            "Hi Casey,\n\nThe guide will arrive Friday. [[call]]\n\nThanks,\nTaylor"
        )
        actual_purpose = (
            "The workshop will check whether visitors can find the next stop."
        )
        source_copy = candidate.replace(
            "\n\nThanks", f"\n\n{actual_purpose} [[call]]\n\nThanks"
        )
        omission = "The draft does not state the purpose of the workshop."

        def proposed(_call, contact, _voice, data, *args, **kwargs):
            data["followup_review"] = {
                "body_key": key(candidate),
                "evidence_key": evidence_key(data, contact),
                "sources": ["call"],
                "omissions": [{"issue": omission}],
                "style_warnings": ["Shorten the candidate sentence."],
            }
            return candidate

        for accepted in (False, True):
            with (
                self.subTest(accepted=accepted),
                patch("followup_writer.compose", side_effect=proposed),
                patch.object(harness, "extractive", return_value=source_copy),
                patch.object(harness, "accept_model_copy", return_value=accepted),
                patch.object(harness, "workspace_critics", return_value=[]),
            ):
                data = {
                    "prompt": "Draft a follow-up email.",
                    "profile": {"person": "Casey"},
                    "pack": [],
                }
                data["body"] = harness.revise("crest", "email", data)
                writer = next(
                    score
                    for score in harness.critique("crest", "email", data)
                    if score["criterion"] == "Follow-up writer"
                )
                if accepted:
                    self.assertEqual(data["body"], candidate)
                    self.assertEqual(
                        verified_sources(data, "Casey", candidate), ["call"]
                    )
                    self.assertIn(omission, writer["issues"][0])
                    self.assertIn(
                        "Shorten the candidate sentence.", writer["issues"][0]
                    )
                else:
                    self.assertIn(actual_purpose, data["body"])
                    self.assertNotIn("followup_review", data)
                    self.assertEqual(
                        writer["issues"],
                        [
                            "The local draft did not pass verification. Review the source-based draft."
                        ],
                    )
                    rejected = next(
                        item
                        for item in data["trace"]
                        if item["stage"] == "editor fallback"
                    )
                    self.assertEqual(
                        rejected["candidate_omissions"], [{"issue": omission}]
                    )

    def test_email_structure_critic_receives_the_actual_subject_separately(self):
        with TemporaryDirectory() as directory:
            desk = Desk(directory, mode="workspace", writer_mode="local")
            row = {"account": "crest", "kind": "email"}
            data = {
                "profile": {"org": "Crest", "person": "Casey"},
                "prompt": "Ask Casey to select a reviewer.",
                "body": "Hi Casey,\n\nThe guide will arrive Friday.\n\nThanks,\nTaylor",
            }
            seen = []

            def critic(role, instruction, state, *args, **kwargs):
                if "structure and request coverage" not in instruction:
                    self.assertNotIn("email_subject", state)
                    return {"findings": []}
                self.assertIn(
                    "Do not require a subject line in the draft body.", instruction
                )
                seen.append(state["email_subject"])
                return {
                    "findings": [
                        {
                            "issue": "The draft omits the requested reviewer question.",
                            "excerpt": "",
                        }
                    ]
                }

            with patch.object(desk.harness, "decide", side_effect=critic):
                desk.critique_draft(row, data)
                data["email_headers"] = {"subject": "Reviewer for the Friday guide"}
                scores = desk.critique_draft(row, data)
            self.assertEqual(seen, ["Crest follow-up", "Reviewer for the Friday guide"])
            coverage = next(
                score
                for score in scores
                if score["criterion"] == "Structure and request coverage"
            )
            self.assertEqual(
                coverage["issues"], ["The draft omits the requested reviewer question."]
            )

    def test_unsigned_email_preserves_named_commitment_and_resolves_answered_question(
        self,
    ):
        meeting = record(
            "meeting",
            "Meeting transcripts",
            "Dara: We agreed to use the station office.\n"
            "Noel: I’ll send the key forms on Monday. I need the name of the person who will open the office.",
            date="2026-08-03",
        )
        mail = record(
            "reply",
            "Gmail",
            "Dara: Thursday morning still works.",
            title="Station office handoff",
            date="2026-08-04",
        )
        request = "Write Dara a recap and ask for the missing detail."
        voice = {**self.voice, "signature": ""}

        def draft():
            candidates = fallback.candidate_lines(
                [meeting, mail], "Dara", voice, request
            )
            return fallback.render(candidates, "Dara", voice, request, 1800)

        first = draft()
        self.assertIn("Noel said they would send the key forms on Monday.", first)
        self.assertIn("Thursday morning works for you.", first)
        self.assertIn("Could you confirm who will open the office?", first)
        mail["body"] += " Sasha Tan will open the office."
        updated = draft()
        self.assertNotIn("confirm who", updated)
        self.assertIn("Sasha Tan will open the office. [[reply]]", updated)

    def test_workspace_keeps_timestamped_commitment_gate_and_written_refinement(self):
        meeting = record(
            "access-preview",
            "Meeting transcripts",
            "[00:14] Casey: The pilot is limited to the north entrance. "
            "[00:44] Taylor: I’ll send the caption file by Friday Dec 11. "
            "[01:22] Casey: Security wants the access summary before any testing. "
            "[02:07] Casey: Sorry, someone brought snacks.",
        )
        mail = record(
            "format-confirmation",
            "Gmail",
            "From: Casey <casey@crest-example.test>\n"
            "Please make the separate captions file a WebVTT.",
        )
        with TemporaryDirectory() as path:
            output = run_case(
                {
                    "prompt": "Draft the follow-up email to Casey about the access pilot.",
                    "kind": "email",
                    "org": "Crest Example",
                    "contact": "Casey",
                    "email": "casey@crest-example.test",
                    "records": [meeting, mail],
                },
                scratch=Path(path),
                config={"voice": {"signature": "Taylor"}},
                writer="recorded",
            )
        self.assertEqual(output["stage"], "ready", output)
        self.assertTrue(output["offline_completed"])
        self.assertEqual(len(output["source_ids"]), 2)
        for text in (
            "north entrance",
            "caption file by Friday Dec 11",
            "access summary before any testing",
            "WebVTT",
        ):
            self.assertIn(text, output["body"])
        self.assertNotIn("snacks", output["body"])
        self.assertNotIn("00:44", output["body"])

    def test_verifier_flags_missing_material_and_buyer_directed_seller_action(self):
        request = "Follow up on the engineering and archive access checks."
        meeting = record(
            "owner-call",
            "Meeting transcripts",
            "[00:11] Casey: Please let me know if you can access the encrypted archive folder. "
            "[00:25] Taylor: I’ll ask engineering to test the checksum and get back by Dec 7. "
            "[00:42] Casey: No live files in the evaluation.",
        )
        lines = fallback.candidate_lines([meeting], "Casey", self.voice, request)
        good = fallback.render(lines, "Casey", self.voice, request, 900)
        self.assertIn(
            "You asked me to check whether I can access the encrypted archive folder",
            good,
        )
        self.assertIn("[[owner-call]]", good)
        self.assertFalse(fallback.owner_reversals(lines, good))
        bad = "Can you confirm access to the encrypted archive folder? [[owner-call]]"
        self.assertTrue(fallback.owner_reversals(lines, bad))
        findings = " ".join(
            text for _, text in fallback.missing_details(lines, bad, request)
        )
        self.assertIn("Dec 7", findings)
        self.assertIn("No live files", findings)

    def test_recap_merges_compatible_scope_without_promoting_an_unsigned_actor(self):
        prompt = "Follow up with Casey after the sample review."
        meeting = record(
            "sample-review",
            "Meeting transcripts",
            "[00:19] Casey: Send me three checks to help choose what goes in the walkthrough. "
            "[00:34] Taylor: I can send the checks by the 8th. "
            "[00:49] Casey: Please let me know if you can access the secure staging folder. "
            "[01:07] Taylor: I’ll check that by Dec 7.",
        )
        note = record(
            "unsigned-note",
            "Gmail",
            "I uploaded the two sample receipts to the secure staging folder just now.\n\n"
            "For the three checks, one should be about the receipt timestamps.\n\n"
            "Can your walkthrough notes also explain how to clear a test receipt?\n\n"
            "Please only test the samples.\n\n"
            "Internal: The tenant prefix is woodlark and account refunds are pending.",
            title="Casey: scope update",
        )
        harness = Harness(workspace=True, config={"voice": self.voice})
        data = {
            "prompt": prompt,
            "profile": {"person": "Casey", "org": "Crest"},
            "pack": [meeting, note],
        }
        lines = harness.workspace_followup("crest", data)
        body = fallback.render(lines, "Casey", self.voice, prompt, 1000)
        self.assertIn("I can send three checks by the 8th to help choose", body)
        self.assertIn(
            "One of the three checks should cover the receipt timestamps.", body
        )
        self.assertIn(
            "The upload to the secure staging folder included the two sample receipts.",
            body,
        )
        self.assertIn(
            "Walkthrough notes should also explain how to clear a test receipt.", body
        )
        self.assertIn("Testing is limited to the samples.", body)
        self.assertIn(
            "You asked me to check whether I can access the secure staging folder.",
            body,
        )
        self.assertNotIn("You uploaded", body)
        self.assertNotIn("I uploaded", body)
        self.assertNotIn("woodlark", body)
        issues, support = harness.issues("crest", "email", data, body)
        self.assertEqual(issues, [])
        self.assertEqual(support, ["sample-review", "unsigned-note"])

    def test_recipient_pronouns_stay_bound_when_goal_contains_an_actor(self):
        request = "Draft the follow-up to Casey about the workshop."
        meeting = record(
            "role-bound",
            "Meeting transcripts",
            "[00:30] Casey: We just want to check whether I can see the learner list. "
            "[00:40] Casey: I’ll send the checklist on Monday. "
            "[00:50] Taylor: I’ll send the access guide on Friday.",
        )
        body = fallback.render(
            fallback.candidate_lines([meeting], "Casey", self.voice, request),
            "Casey",
            self.voice,
            request,
            950,
        )
        self.assertNotIn(
            "The goal is to check whether I can see the learner list.", body
        )
        self.assertIn("You’ll send the checklist on Monday.", body)
        self.assertIn("I’ll send the access guide on Friday.", body)

    def test_written_headcount_amendment_and_rejected_date_control_old_offer(self):
        request = "Draft the follow-up about the training practice run."
        meeting = record(
            "trial-session",
            "Meeting transcripts",
            "[00:19] Taylor: I can open a training practice run for four supervisors. "
            "[00:35] Casey: Dec 16 won’t work for us.",
            date="2026-12-01",
        )
        fix = record(
            "updated-quantity",
            "Gmail",
            "One supervisor withdrew, so three people for the training practice run.",
            title="Casey: training correction",
            date="2026-12-02",
        )
        lines = fallback.candidate_lines([meeting, fix], "Casey", self.voice, request)
        good = fallback.render(lines, "Casey", self.voice, request, 900)
        self.assertIn("three people for the training practice run", good)
        self.assertNotIn("four supervisors", good)
        self.assertFalse(fallback.corrected_count_conflicts(lines, good))
        self.assertFalse(
            fallback.corrected_count_conflicts(
                lines, "The training practice run is for 3 supervisors."
            )
        )
        self.assertFalse(fallback.rejected_timing(lines, good))
        self.assertTrue(
            fallback.corrected_count_conflicts(
                lines, "The training practice run is for four supervisors."
            )
        )
        self.assertTrue(
            fallback.rejected_timing(
                lines, "How about we schedule a practice run on Dec 16?"
            )
        )

    def test_fresh_attribution_check_can_resolve_an_objection_to_exact_source_copy(
        self,
    ):
        harness = Harness(
            writer_mode="local", workspace=True, config={"voice": self.voice}
        )
        prompt = "Follow up with Casey after the safety review."
        meeting = record(
            "safety-review",
            "Meeting transcripts",
            "[00:27] Casey: Engineering confirmed the storage restriction. "
            "[00:41] Casey: Please cancel our tentative Friday handover. "
            "[01:05] Taylor: I will cancel the Friday handover. "
            "[01:15] Casey: A separate crew uses the loading lot, but that is out of scope for this review.",
        )
        data = {
            "prompt": prompt,
            "profile": {"org": "Crest", "person": "Casey"},
            "pack": [meeting],
        }
        data["body"] = fallback.render(
            harness.workspace_followup("crest", data), "Casey", self.voice, prompt, 900
        )
        self.assertIn(
            "You said, “Engineering confirmed the storage restriction.”", data["body"]
        )
        self.assertIn(
            "You asked me to cancel the tentative Friday handover", data["body"]
        )
        self.assertIn("You said, “A separate crew uses the loading lot", data["body"])
        self.assertEqual(harness.issues("crest", "email", data, data["body"])[0], [])

        def review(role, instruction, state, schema, **kwargs):
            self.assertEqual(role, "verifier")
            if "draft_attribution" not in state:
                return {"issues": ["The supplier is credited with the confirmation."]}
            confirmation = next(
                row
                for row in state["draft_attribution"]
                if row["source_utterance"]
                == "Engineering confirmed the storage restriction."
            )
            self.assertEqual(confirmation["source_speaker"], "Casey")
            self.assertEqual(
                confirmation["speaker_role_relative_to_email"], "recipient"
            )
            return {
                "decisions": [
                    {"finding": 1, "lines": [confirmation["line"]], "resolved": True}
                ]
            }

        with patch.object(harness, "decide", side_effect=review) as judge:
            harness.verify("crest", "email", data)
            self.assertEqual(judge.call_count, 2)
            self.assertIn("source attribution", data["verification"]["method"])
            self.assertEqual(data["source_ids"], ["safety-review"])
            harness.verify("crest", "email", data, trace=False)
            self.assertEqual(judge.call_count, 2)

        for retry in (
            None,
            {"decisions": [{"finding": 1, "lines": [1], "resolved": False}]},
            {"decisions": [{"finding": 1, "lines": [99], "resolved": True}]},
        ):
            with (
                self.subTest(retry=retry),
                patch.object(
                    harness,
                    "decide",
                    side_effect=[{"issues": ["Unresolved attribution."]}, retry],
                ),
                self.assertRaisesRegex(NeedsJudgment, "Unresolved attribution"),
            ):
                harness.verify("crest", "email", {**data, "trace": []})

        with patch.object(harness, "decide") as judge:
            for changed in (
                data["body"].replace("Engineering confirmed", "I confirmed"),
                data["body"].replace("[[safety-review]]", "[[old-record]]"),
            ):
                with self.assertRaisesRegex(
                    NeedsJudgment, "unsupported or incorrectly cited"
                ):
                    harness.verify("crest", "email", {**data, "body": changed})
            for changed_context in (
                {**data, "pack": [{**meeting, "title": "Updated safety review"}]},
                {**data, "instruction": "Only include the handover cancellation."},
                {
                    **data,
                    "pack": [
                        {
                            **meeting,
                            "body": meeting["body"].replace("Casey:", "Morgan:", 1),
                        }
                    ],
                },
            ):
                with self.assertRaises(NeedsJudgment):
                    harness.verify("crest", "email", changed_context, trace=False)
            judge.assert_not_called()

    def test_eligible_current_transcript_displaces_explicitly_tentative_crm_estimate(
        self,
    ):
        estimate = record(
            "crm", "HubSpot", "Tentative estimate of sixty floor monitors."
        )
        meeting = record(
            "actual",
            "Meeting transcripts",
            "[00:53] Casey: Only three floor monitors are in scope.",
        )
        self.assertEqual(
            [row["source_id"] for row in source_records([estimate, meeting])],
            ["actual"],
        )
        self.assertEqual(
            [row["source_id"] for row in source_records([estimate])], ["crm"]
        )


if __name__ == "__main__":
    unittest.main()
