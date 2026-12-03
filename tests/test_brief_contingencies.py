import unittest

from harness import Harness
from judgments import NeedsJudgment


class DecisionBriefContingencyTest(unittest.TestCase):
    def test_immediate_ability_has_a_named_owner_and_does_not_make_a_promise(self):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Write a decision brief for the records shipment and explain what we can send today.",
            "pack": [
                {
                    "id": "shipment-permission",
                    "folder": "docs",
                    "body": "Facilities approved releasing 12 empty archive boxes.",
                },
                {
                    "id": "coordinator",
                    "folder": "meetings",
                    "body": "Nora Jean: I can release the sealed folders today if compliance signs off.\n"
                    "Pablo Orr: I cannot release the checked folders now.\n"
                    "Mina Cole: We can release the spare labels today.\n"
                    "Ravi Kapoor: I can release the 12 empty archive boxes today.",
                },
            ],
        }
        requirement = "Ravi Kapoor can release the 12 empty archive boxes today."
        self.assertEqual(
            [
                row
                for row in harness.coverage_plan("records", "brief", data)
                if row["category"] == "immediate action"
            ],
            [
                {
                    "category": "immediate action",
                    "heading": "Next step",
                    "source_id": "coordinator",
                    "text": requirement,
                }
            ],
        )
        body = harness.draft("records", "brief", data)
        self.assertIn(requirement + " [[coordinator]]", body)
        harness.verify("records", "brief", {**data, "body": body})
        for invalid in (
            "Ravi Kapoor will release the 12 empty archive boxes today.",
            "Ravi Kapoor can release the 21 empty archive boxes today.",
            "Nora Jean can release the sealed folders today.",
            "Pablo Orr can release the checked folders now.",
            "Mina Cole can release the spare labels today.",
        ):
            with (
                self.subTest(copy=invalid),
                self.assertRaisesRegex(NeedsJudgment, "unsupported"),
            ):
                harness.verify(
                    "records",
                    "brief",
                    {**data, "body": body.replace(requirement, invalid)},
                )

    def test_operational_hold_and_partial_release_survive_initial_copy_and_revision(
        self,
    ):
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "prompt": "Write a decision brief for the warehouse. Cover what can move now and when to pause dispatch.",
            "pack": [
                {
                    "id": "runbook",
                    "folder": "docs",
                    "body": "The warehouse approved shipping 9 spare belts. "
                    "The warehouse cannot ship repaired motors until engineering signs the test register.",
                },
                {
                    "id": "shift-note",
                    "folder": "email",
                    "body": "Mina Cole: I will check the test register on Tuesday. "
                    "The shift lead requested us to keep the freight pickup unbooked pending engineering sign-off. "
                    "If engineering clears only some repaired motors, ship only the approved motors. "
                    "If fewer records arrive, share only those. "
                    "The courier asked us to keep the loading window unbooked until they hear back.",
                },
            ],
        }
        expected = {
            "Discussion": [
                "The warehouse cannot ship repaired motors until engineering signs the test register. [[runbook]]",
                "The shift lead requested that the freight pickup stay unbooked pending engineering sign-off. [[shift-note]]",
            ],
            "Next step": [
                "Mina Cole reported: “If engineering clears only some repaired motors, ship only the approved motors.” [[shift-note]]"
            ],
        }
        requirements = harness.coverage_plan("warehouse", "brief", data)
        self.assertEqual(
            [row["category"] for row in requirements],
            [
                "blocked action",
                "scheduling hold",
                "confirmed follow-up",
                "partial-clearance fallback",
            ],
        )
        first = harness.draft("warehouse", "brief", data)
        revised = harness.revise("warehouse", "brief", {**data, "body": first})
        for body in (first, revised):
            sections = {
                chunk.splitlines()[0]: chunk.splitlines()[1:]
                for chunk in body.split("## ")[1:]
            }
            for heading, lines in expected.items():
                for line in lines:
                    self.assertEqual(sections[heading].count(line), 1)
            self.assertIn("approved shipping 9 spare belts", body)
            self.assertNotIn("until they hear back", body)
            self.assertNotIn("only those", body)
            self.assertEqual(
                harness.coverage_findings("warehouse", "brief", data, body), []
            )
            harness.verify("warehouse", "brief", {**data, "body": body})
        for old, new in (
            ("stay unbooked", "stay booked"),
            ("ship only the approved motors", "ship all repaired motors"),
            ("approved motors.” [[shift-note]]", "approved motors.” [[runbook]]"),
        ):
            with (
                self.subTest(change=new),
                self.assertRaisesRegex(NeedsJudgment, "unsupported"),
            ):
                harness.verify(
                    "warehouse", "brief", {**data, "body": first.replace(old, new)}
                )
