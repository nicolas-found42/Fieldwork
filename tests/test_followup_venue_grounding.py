import unittest

import followup_edit
import followup_writer as writer
from harness import Harness
from judgments import key


class VenueGroundingTests(unittest.TestCase):
    def setUp(self):
        self.pack = [
            {
                "id": "activity",
                "source": "Meeting transcripts",
                "title": "Workshop plan",
                "body": "Nia: We will run the workshop at the ceramics studio.",
            },
            {
                "id": "arrival",
                "source": "Gmail",
                "title": "Visitor access",
                "body": "Please use the north lobby on Harbour Road for the workshop.",
            },
        ]
        _, self.index = writer.numbered_spans(writer.source_records(self.pack))
        self.rows = writer.venue_evidence(self.index)
        self.wrong = "The workshop will be held at the Harbour Road north lobby."
        self.entry = "Please use the Harbour Road north lobby to enter."
        self.right = "The workshop will be held at the ceramics studio."

    def test_event_and_arrival_are_independent_relations(self):
        self.assertEqual(writer.venue_conflict(self.wrong, self.rows), 2)
        self.assertEqual(
            writer.venue_conflict(
                "At the north lobby on Harbour Road, we will run the workshop.",
                self.rows,
            ),
            2,
        )
        for sentence in (
            self.entry,
            self.right,
            "Enter via the Harbour Road north lobby for the workshop at the ceramics studio.",
            "Who can let our instructor in at the north lobby on Harbour Road?",
            "The workshop will not take place at the Harbour Road north lobby.",
            "We won't run the workshop at the Harbour Road north lobby.",
        ):
            with self.subTest(sentence=sentence):
                self.assertIsNone(writer.venue_conflict(sentence, self.rows))

    def test_named_route_is_not_automatically_an_event_site(self):
        index = {
            1: (
                "activity",
                "The inspection will be conducted at the west inspection platform.",
            ),
            2: ("arrival", "Arrive via the paved path by the kiln."),
        }
        evidence = writer.venue_evidence(index)
        self.assertEqual(
            writer.venue_conflict(
                "The inspection is at the paved path by the kiln.", evidence
            ),
            2,
        )
        self.assertIsNone(
            writer.venue_conflict("Arrive via the paved path by the kiln.", evidence)
        )
        index[3] = (
            "alternate",
            "The inspection will be conducted at the paved path by the kiln.",
        )
        self.assertIsNone(
            writer.venue_conflict(
                "The inspection is at the paved path by the kiln.",
                writer.venue_evidence(index),
            )
        )

    def test_wrong_venue_is_removed_before_model_review_and_blocked_for_fixed_copy(
        self,
    ):
        proposed = {
            "sentences": [
                {"text": self.wrong, "paragraph": 1, "references": [1, 2]},
                {"text": self.right, "paragraph": 1, "references": [1]},
                {"text": self.entry, "paragraph": 2, "references": [2]},
            ]
        }
        rejected = []
        retained = writer.checked_sentences(
            proposed, self.index, 30, provisional=True, rejected=rejected
        )
        self.assertEqual([item["text"] for item in retained], [self.right, self.entry])
        self.assertRegex(rejected[0]["reason"], "puts the activity at an access point")
        with self.assertRaisesRegex(ValueError, "puts the activity at an access point"):
            writer.grounded_sentences(proposed["sentences"], [], self.index, "Nia", 30)
        with self.assertRaisesRegex(ValueError, "puts the activity at an access point"):
            followup_edit.grounded_sentences(
                [self.wrong], {1: [1, 2]}, self.index, "Nia", {"activity"}
            )

    def test_current_guard_rejects_an_older_receipt_for_the_wrong_site(self):
        data = {"pack": self.pack}
        for sentence, expected in (
            (self.wrong, None),
            (self.right, ["activity", "arrival"]),
        ):
            body = f"Hi Nia,\n\n{sentence} [[activity]] [[arrival]]\n\nThanks"
            data["followup_review"] = {
                "body_key": key(body),
                "evidence_key": writer.evidence_key(data, "Nia"),
                "sources": ["activity", "arrival"],
            }
            self.assertEqual(writer.verified_sources(data, "Nia", body), expected)

    def test_email_qualifiers_do_not_hide_real_punctuation_failures(self):
        voice = {"max_sentence_words": 30}
        for sentence in (
            "The session covers the diagnostic check, excluding camera access and hot work.",
            "Bring the intake sheet, including the date and location.",
            "The tour follows the original plan, except for the garden and mezzanine.",
            "The trial applies to first shift, but not weekends or holidays.",
        ):
            with self.subTest(sentence=sentence):
                self.assertEqual(writer.email_style_issues(sentence, set(), voice), [])
        for sentence in (
            "The session excludes camera access, field rewiring and hot work.",
            "The session covers the diagnostic check, excluding camera access, field rewiring and hot work.",
        ):
            with self.subTest(sentence=sentence):
                self.assertTrue(
                    any(
                        "Oxford comma" in issue
                        for issue in writer.email_style_issues(sentence, set(), voice)
                    )
                )

    def test_adoption_preserves_supported_details_but_still_blocks_unowned_commitments(
        self,
    ):
        pack = [
            *self.pack,
            {
                "id": "scope",
                "source": "Notion",
                "title": "Workshop scope",
                "body": "The ceramics instruction covers a short shaping session. Camera access and hot work are excluded.",
            },
        ]
        data = {
            "pack": pack,
            "profile": {"person": "Nia", "org": "Fallow Makers"},
            "voice_profile": {"signature": ""},
        }
        harness = Harness(workspace=True, writer_mode="recorded")

        def offer(sentence, cite):
            body = f"Hi Nia,\n\n{sentence} [[{pack[cite - 1]['id']}]]\n\nThanks"
            data["followup_review"] = {
                "body_key": key(body),
                "evidence_key": writer.evidence_key(data, "Nia"),
                "sources": [pack[cite - 1]["id"]],
                "sentences": [{"text": sentence, "references": [cite]}],
            }
            return body

        sentence = "The ceramics instruction covers a short shaping session, excluding camera access and hot work."
        self.assertTrue(
            harness.accept_model_copy(
                "fallow-makers", "email", data, offer(sentence, 3)
            )
        )
        sentence = "We will use the Harbour Road north lobby to enter."
        self.assertFalse(
            harness.accept_model_copy(
                "fallow-makers", "email", data, offer(sentence, 2)
            )
        )


if __name__ == "__main__":
    unittest.main()
