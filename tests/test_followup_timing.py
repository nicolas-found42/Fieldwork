"""Protect proposed dates and explicit lack of agreement in customer follow-ups."""

import json
import unittest

from followup_writer import (
    compose,
    grounded_sentences,
    missing_open_items,
    numbered_spans,
    promoted_timing,
    requested_open_items,
    source_records,
)

REQUEST = "Recap the dispatch pilot and mention the open question about timing of the audit packet. Ask who should review it."
SOURCE = {
    "id": "dispatch-call",
    "source": "Meeting transcripts",
    "title": "Dispatch pilot",
    "body": (
        "The pilot uses the west dispatch bay.\n"
        "Maya asked whether the audit packet could be ready Monday.\n"
        "Monday timing was left open.\n"
        "Maya should confirm which dispatcher will review the audit packet."
    ),
}


class FollowupTimingTests(unittest.TestCase):
    def test_proposed_day_and_unanswered_status_enter_independent_verifier_together(
        self,
    ):
        drafts = []
        checked = []

        def writer(instruction, state, timeout, tokens, schema):
            drafts.append(state)
            return json.dumps(
                {
                    "sentences": [
                        {
                            "text": "The pilot uses the west dispatch bay.",
                            "paragraph": 1,
                            "references": [1],
                        },
                        {
                            "text": "The audit packet timing remains an open question.",
                            "paragraph": 2,
                            "references": [2],
                        },
                        {
                            "text": "Which dispatcher should review the audit packet?",
                            "paragraph": 2,
                            "references": [4],
                        },
                    ]
                }
            )

        def verify(instruction, state, timeout, tokens, schema):
            checked.extend(state["sentences"])
            return json.dumps(
                {
                    "verdicts": [
                        {"sentence": row["sentence"], "status": "supported"}
                        for row in checked
                    ],
                    "evidence_choices": [
                        {"sentence": row["sentence"], "references": row["references"]}
                        for row in checked
                    ],
                    "coverage": [],
                    "corrections": [],
                    "omissions": [],
                }
            )

        data = {"pack": [SOURCE]}
        rendered = compose(
            writer,
            "Maya Solis",
            {
                "greeting": "Hi",
                "closing": "Thanks,",
                "signature": "",
                "max_sentence_words": 26,
            },
            data,
            REQUEST,
            12,
            400,
            verification_call=verify,
            plan_evidence=False,
        )
        self.assertEqual(len(drafts), 1)
        self.assertIn(
            "You asked whether the audit packet could be ready Monday.", rendered
        )
        self.assertIn("Monday timing was left open.", rendered)
        self.assertEqual(checked[1]["references"], [2])
        self.assertEqual(checked[2]["references"], [2, 3])
        self.assertIn("Which dispatcher should review the audit packet?", rendered)
        self.assertEqual(data["followup_review"]["omissions"], [])

    def test_firm_date_followed_by_a_question_still_does_not_cover_open_timing(self):
        records, spans = numbered_spans(source_records([SOURCE]))
        items = requested_open_items(REQUEST, records)
        self.assertEqual(len(items), 1)
        promoted = [
            {
                "text": "We will send the audit packet Monday, could you confirm?",
                "references": [2],
            }
        ]
        self.assertEqual(promoted_timing(items, promoted)[0]["references"], [2, 3])
        self.assertTrue(missing_open_items(items, promoted))
        unresolved = [
            {"text": "Could the audit packet be ready Monday?", "references": [2]}
        ]
        self.assertEqual(promoted_timing(items, unresolved), [])
        self.assertEqual(missing_open_items(items, unresolved), [])
        with self.assertRaisesRegex(ValueError, "Keep the proposed timing open"):
            grounded_sentences(
                [{**promoted[0], "paragraph": 1, "references": [1]}],
                [{"sentence": 1, "references": [2]}],
                spans,
                "Maya Solis",
                26,
                open_items=items,
            )

    def test_later_resolution_or_explicit_request_to_omit_tentative_dates_wins(self):
        packet = {
            **SOURCE,
            "body": SOURCE["body"]
            + "\nThe audit packet deadline was later confirmed for Tuesday.",
        }
        closed, _ = numbered_spans(source_records([packet]))
        self.assertEqual(requested_open_items(REQUEST, closed), [])
        records, _ = numbered_spans(source_records([SOURCE]))
        self.assertEqual(
            requested_open_items(REQUEST + " Omit tentative dates.", records), []
        )
