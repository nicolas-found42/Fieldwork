"""Protect proposed dates and explicit lack of agreement in customer follow-ups."""

import json
import unittest

from followup_writer import (
    EVIDENCE_POINTS,
    POINT_COPY,
    compose,
    grounded_sentences,
    missing_open_items,
    numbered_spans,
    promoted_timing,
    requested_open_items,
    source_records,
    text_only,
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
    def test_time_abbreviation_has_one_terminal_period(self):
        self.assertEqual(
            text_only("We start at 7 p.m..", "", [1]), "We start at 7 p.m."
        )
        self.assertEqual(
            text_only("We start at 9 a.m. sharp.", "", [1]), "We start at 9 a.m. sharp."
        )

    def test_confirmed_mail_daypart_supplements_good_copy_before_fresh_review(self):
        pack = [
            {
                "id": "training-call",
                "title": "Workshop handoff",
                "source": "Meeting transcripts",
                "authority": "provider",
                "meeting_date": "2026-03-04",
                "body": "Cam: We agreed to try the first handoff on Tuesday, March 10.\nTaylor: I’ll send the route card on Monday, March 9. I need the name of the person who will open the room.",
            },
            {
                "id": "followup-mail",
                "title": "Workshop handoff timing",
                "source": "Gmail",
                "authority": "provider",
                "modified_at": "2026-03-05T10:00:00Z",
                "body": "From: Cam <cam@example.test>\nThe Tuesday handoff is unchanged. Tuesday afternoon still works.",
            },
            {
                "id": "internal",
                "title": "Internal only",
                "source": "Email",
                "authority": "provider",
                "body": "Internal only: hide the outdated security code daffodil.",
            },
        ]
        _, index = numbered_spans(source_records(pack))
        refs = {
            needle: next(
                number for number, (_, text) in index.items() if needle in text
            )
            for needle in ("first handoff", "route card", "Tuesday afternoon")
        }
        reviewed = []

        def model(instruction, state, timeout, tokens, schema):
            self.assertNotIn("daffodil", json.dumps(state))
            if schema == EVIDENCE_POINTS:
                self.assertTrue(
                    any(
                        "afternoon" in row["detail"] for row in state["current_details"]
                    )
                )
                return json.dumps(
                    {
                        "points": [
                            {
                                "point": "Current handoff date",
                                "references": [refs["first handoff"]],
                                "importance": "essential",
                            },
                            {
                                "point": "Route card and person who will open the room",
                                "references": [refs["route card"]],
                                "importance": "essential",
                            },
                        ]
                    }
                )
            self.assertEqual(schema, POINT_COPY)
            return json.dumps(
                {
                    "sentences": [
                        {
                            "text": "I’ll send the route card on Monday, March 9.",
                            "paragraph": 1,
                            "point_id": 2,
                        },
                        {
                            "text": "The first handoff is set for Tuesday, March 10.",
                            "paragraph": 1,
                            "point_id": 1,
                        },
                        {
                            "text": "Could you confirm who will open the room.",
                            "paragraph": 2,
                            "point_id": 2,
                        },
                    ]
                }
            )

        def verify(instruction, state, timeout, tokens, schema):
            reviewed.extend(state["sentences"])
            return json.dumps(
                {
                    "verdicts": [
                        {"sentence": item["sentence"], "status": "supported"}
                        for item in reviewed
                    ],
                    "evidence_choices": [
                        {"sentence": item["sentence"], "references": item["references"]}
                        for item in reviewed
                    ],
                    "coverage": [
                        {
                            "point": point,
                            "sentences": [
                                item["sentence"]
                                for item in reviewed
                                if item.get("point_id") == point
                            ],
                        }
                        for point in (1, 2)
                    ],
                    "corrections": [],
                    "omissions": [],
                }
            )

        task = {"pack": pack}
        copy = compose(
            model,
            "Cam",
            {
                "greeting": "Hi",
                "closing": "Thanks,",
                "signature": "Taylor",
                "max_sentence_words": 30,
            },
            task,
            "Write Cam a follow-up and ask who will open the room.",
            20,
            1800,
            strategy="points",
            verification_call=verify,
        )
        self.assertIn("The first handoff is set for Tuesday, March 10.", copy)
        self.assertIn("Tuesday afternoon works for you. [[followup-mail]]", copy)
        self.assertIn("Could you confirm who will open the room?", copy)
        self.assertEqual(copy.count("?"), 1)
        check = next(item for item in reviewed if "afternoon" in item["text"])
        self.assertEqual(check["references"], [refs["Tuesday afternoon"]])
        self.assertEqual(
            task["followup_review"]["sources"], ["followup-mail", "training-call"]
        )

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
