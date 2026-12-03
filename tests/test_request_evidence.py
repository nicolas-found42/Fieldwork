import unittest
from unittest.mock import patch

from harness import Harness
from judgments import confirmed_task, task_evidence, verify_lines
from outputs import task_items


class RequestEvidenceTests(unittest.TestCase):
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
