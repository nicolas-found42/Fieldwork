"""Regression checks for the contributor-only citation audit."""

import tempfile
import unittest
from pathlib import Path

from development_citations import EVIDENCE, build_request, load, replay


class DevelopmentCitationTests(unittest.TestCase):
    def setUp(self):
        self.cases = load(EVIDENCE / "citations.json")
        self.receipt = load(EVIDENCE / "citation-receipt.json")

    def test_a_changed_public_paragraph_stops_before_model_request(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            for case in self.cases:
                path = root / case["source"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    "The previous evidence was removed.\n", encoding="utf-8"
                )
            with self.assertRaisesRegex(ValueError, "paragraph missing or changed"):
                build_request(self.cases, root)

    def test_a_reworded_claim_needs_a_new_receipt(self):
        self.cases[0]["claim"] = "Delivery can skip the review queue."
        request = build_request(self.cases)
        with self.assertRaisesRegex(ValueError, "different request"):
            list(replay(self.cases, request, self.receipt))

    def test_confident_unsupported_evidence_does_not_verify_a_positive_case(self):
        request = build_request(self.cases)
        answer = self.receipt["response"]["answers"]["review_before_delivery"]
        answer["choice"] = "says_nothing"
        answer["probabilities"] = {"supports": 0, "contradicts": 0, "says_nothing": 1}
        with self.assertRaisesRegex(ValueError, "review required"):
            list(replay(self.cases, request, self.receipt))

    def test_invented_quote_never_enters_the_request(self):
        request = build_request(self.cases)
        self.assertNotIn("invented_quote", request["state"])
        self.assertNotIn("invented_quote", request["questions"])

    def test_malformed_answers_object_has_a_specific_error(self):
        request = build_request(self.cases)
        self.receipt["response"]["answers"] = []
        with self.assertRaisesRegex(TypeError, "Expected an object of Jev answers"):
            list(replay(self.cases, request, self.receipt))

    def test_malformed_probabilities_have_a_case_specific_error(self):
        request = build_request(self.cases)
        answer = self.receipt["response"]["answers"]["review_before_delivery"]
        answer["probabilities"] = []
        with self.assertRaisesRegex(
            ValueError, "review_before_delivery: malformed Choice answer"
        ):
            list(replay(self.cases, request, self.receipt))
