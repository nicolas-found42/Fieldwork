import json
import unittest
from unittest.mock import patch

from harness import Harness
from judgments import (
    NeedsJudgment,
    confirmed_task,
    evidence_from,
    task_evidence,
    verify_lines,
)
from outputs import task_items


def source(identity, body, *, meeting=None, modified=None):
    return {
        "id": identity,
        "body": body,
        "source": "Meeting transcripts" if meeting else "Gmail",
        "folder": "meetings" if meeting else "email",
        "authority": "provider",
        "meeting_date": meeting,
        "modified_at": modified,
    }


def rows(pack):
    return [
        (text, fact.source_id)
        for fact in task_evidence(pack)
        if (text := confirmed_task(fact))
    ]


def check(copy, pack):
    return verify_lines(copy, pack, "task", set(), set())


class TaskCommitmentTest(unittest.TestCase):
    def test_same_owner_confirmed_correction_replaces_stale_export_and_citation(self):
        meeting = source(
            "m1",
            "Nora Chen: I’ll send the sampling notes by Tuesday, March 10.\n"
            "Omar Reed: I will reserve the studio by Tuesday, March 10.\n"
            "Mina Park: I will label the samples.",
            meeting="2026-03-09",
            modified="2026-03-13T12:00:00Z",
        )
        change = source(
            "e2",
            "Nora Chen: I can send the sampling notes Thursday, March 12. "
            "Tuesday is no longer possible.",
            modified="2026-03-10T13:00:00Z",
        )
        pack = [change, meeting]
        self.assertEqual(
            dict(rows(pack)),
            {
                "Task: Send the sampling notes | Owner: Nora Chen | Due: Thursday, March 12": "e2",
                "Task: Reserve the studio | Owner: Omar Reed | Due: Tuesday, March 10": "m1",
                "Task: Label the samples | Owner: Mina Park": "m1",
            },
        )
        revised = next(text for text, origin in rows(pack) if origin == "e2")
        copy = f"- {revised} [[e2]]"
        self.assertEqual(check(copy, pack), ([], ["e2"]))
        exported = task_items(copy, {"e2", "m1"}, explicit=True)
        self.assertEqual(
            exported,
            [
                {
                    "title": "Send the sampling notes",
                    "owner": "Nora Chen",
                    "due": "Thursday, March 12",
                    "source_ids": ["e2"],
                }
            ],
        )
        for source_id in ("m1", "e2"):
            self.assertTrue(
                check(
                    f"- {revised.replace('Thursday, March 12', 'Tuesday, March 10')} [[{source_id}]]",
                    pack,
                )[0]
            )
        self.assertTrue(check(f"- {revised} [[m1]]", pack)[0])

    def test_availability_is_not_a_promise_without_a_matching_change(self):
        meeting = source(
            "meeting",
            "Priya Bell: I will sign the shipment sheet by Monday.\n"
            "Omar Reed: I will sign the shipment sheet by Wednesday.",
            meeting="2026-04-01",
        )
        update = source(
            "email",
            "Priya Bell: I can sign the shipment sheet Thursday. "
            "Tuesday is no longer possible.\n"
            "Omar Reed: I could sign the shipment sheet on Friday if needed.\n"
            "Alma Cole: I can send a note on Friday instead.",
            modified="2026-04-02T09:00:00Z",
        )
        self.assertEqual(
            dict(rows([meeting, update])),
            {
                "Task: Sign the shipment sheet | Owner: Priya Bell | Due: Monday": "meeting",
                "Task: Sign the shipment sheet | Owner: Omar Reed | Due: Wednesday": "meeting",
            },
        )
        self.assertFalse(any(confirmed_task(fact) for fact in evidence_from([update])))

    def test_structured_updates_replace_natural_rows_without_changing_other_actions(
        self,
    ):
        original = source(
            "prior",
            "Inez Hart: I will send the depot map by Sunday.\n"
            "Inez Hart: I will send the depot checklist by Sunday.",
            meeting="2026-05-07",
        )
        new = source(
            "current",
            "Task: Send the depot map | Owner: Inez Hart | Due: 2026-05-14",
            modified="2026-05-08T18:00:00Z",
        )
        self.assertEqual(
            dict(rows([original, new])),
            {
                "Task: Send the depot checklist | Owner: Inez Hart | Due: Sunday": "prior",
                "Task: Send the depot map | Owner: Inez Hart | Due: 2026-05-14": "current",
            },
        )
        self.assertTrue(
            check(
                "Task: Send the depot map | Owner: Inez Hart | Due: Sunday [[prior]]",
                [new, original],
            )[0]
        )
        self.assertEqual(
            check(
                "Task: Send the depot map | Owner: Inez Hart | Due: 2026-05-14 [[current]]",
                [new, original],
            ),
            ([], ["current"]),
        )

    def test_structured_prior_can_be_replaced_by_an_explicit_own_promise(self):
        old = source(
            "old",
            "Task: Deliver the wiring diagram | Owner: Rina Bell | Due: 2026-06-09",
            modified="2026-06-07T13:00:00+00:00",
        )
        new = source(
            "new",
            "Rina Bell: I will deliver the wiring diagram by June 11.",
            modified="2026-06-07T10:00:00-04:00",
        )
        self.assertEqual(
            rows([new, old]),
            [
                (
                    "Task: Deliver the wiring diagram | Owner: Rina Bell | Due: June 11",
                    "new",
                )
            ],
        )

    def test_scope_requires_event_order_owner_and_distinct_replacement(self):
        meeting = source(
            "original",
            "Dale Kim: I will send the complete roster by Thursday, July 9.",
            meeting="2026-07-07",
        )
        unsupported = [
            source(
                "same-day",
                "Dale Kim: I can send the complete roster Friday, July 10 instead.",
                modified="2026-07-07T14:00:00Z",
            ),
            source(
                "same-weekday",
                "Dale Kim: I can send the complete roster Thursday instead.",
                modified="2026-07-08T12:00:00Z",
            ),
            source(
                "other-negated-date",
                "Dale Kim: I can send the complete roster Friday, July 10. Saturday is no longer possible.",
                modified="2026-07-08T14:00:00Z",
            ),
            source(
                "third-party",
                "Sara Cole: I can send the complete roster on Friday instead.",
                modified="2026-07-08T15:00:00Z",
            ),
        ]
        self.assertEqual(
            rows([*unsupported, meeting]),
            [
                (
                    "Task: Send the complete roster | Owner: Dale Kim | Due: Thursday, July 9",
                    "original",
                )
            ],
        )

    def test_task_review_receives_current_commitments_and_allows_unknown_dates(self):
        old = source(
            "call",
            "Mara Bell: I’ll book the freight bay by Monday.\n"
            "Dara Phelps: I’ll print the labels. I don’t have a date yet.",
            meeting="2026-08-03",
        )
        current = source(
            "reply",
            "Mara Bell: I can book the freight bay Wednesday instead.",
            modified="2026-08-04T13:00:00Z",
        )
        data = {
            "prompt": "Extract these actions with owners and deadlines.",
            "pack": [old, current],
            "body": "# Tasks\n\n## Confirmed actions\n\n"
            "- Task: Book the freight bay | Owner: Mara Bell | Due: Wednesday [[reply]]\n"
            "- Task: Print the labels | Owner: Dara Phelps [[call]]",
        }
        harness = Harness(writer_mode="auto", workspace=True)

        def decision(payload, **options):
            state = json.loads(payload["prompt"])
            rubric = payload["system"]
            if "current_tasks" in state:
                self.assertEqual(
                    state["current_tasks"],
                    [
                        {
                            "action": "print the labels",
                            "owner": "Dara Phelps",
                            "due_date": None,
                            "source_id": "call",
                        },
                        {
                            "action": "book the freight bay",
                            "owner": "Mara Bell",
                            "due_date": "Wednesday",
                            "source_id": "reply",
                        },
                    ],
                )
                self.assertNotIn("evidence", state)
                self.assertIn("An undated row is complete", rubric)
            return '{"issues":[]}' if "citations" in state else '{"findings":[]}'

        with patch("harness.generate", side_effect=decision) as local:
            scores = harness.workspace_critics("task", data, None, 15, {})
            self.assertTrue(all(result["passed"] for result in scores))
            harness.verify("test-account", "task", data)
            self.assertEqual(data["source_ids"], ["call", "reply"])
            self.assertEqual(local.call_count, 5)
            for before, after in (
                ("Wednesday", "Monday"),
                ("Dara Phelps [[call]]", "Dara Phelps | Due: Thursday [[call]]"),
                ("Dara Phelps [[call]]", "Mara Bell [[call]]"),
            ):
                bad = {**data, "body": data["body"].replace(before, after)}
                with self.assertRaisesRegex(NeedsJudgment, "unsupported"):
                    harness.verify("test-account", "task", bad)
            self.assertEqual(local.call_count, 5)


if __name__ == "__main__":
    unittest.main()
