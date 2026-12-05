import tempfile
import unittest
from pathlib import Path

from practice_walkthrough import PROCEDURE, load

from desk import Desk


class PracticeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.source = load(self.desk)

    def propose(self, **fields):
        return self.desk.practice_action(
            {
                "action": "preview_practice",
                "data": {"sources": [self.source], **fields},
            }
        )

    def save(self, identity="", revision=None, **updates):
        preview = self.propose()
        data = {
            "title": "Restart and verify",
            "sources": [self.source],
            "criteria": [0, 1],
            "reviewed": True,
            "digests": [row["digest"] for row in preview["packet"]],
        }
        return self.desk.practice_action(
            {
                "action": "save_practice",
                "id": identity,
                "revision": revision,
                "data": {**data, **updates},
            }
        )["id"]

    def assess(self, identity, answer, **updates):
        return self.desk.practice_action(
            {
                "action": "assess_practice",
                "id": identity,
                "revision": updates.pop("revision", 1),
                "data": {"answer": answer, "reviewed": True, **updates},
            }
        )["attempt"]

    def versions(self, identity):
        return self.desk.practice_records(identity)["versions"]

    def test_offline_attempt_distinguishes_correct_step_and_cited_omission(self):
        self.assertFalse(self.desk.state()["online"])
        self.assertIsNone(self.desk.state()["session"])
        self.assertEqual(self.desk.state()["accounts"], {})
        identity = self.save()
        first = self.assess(identity, "I would reboot the equipment.")
        self.assertEqual(first, 1)
        [version] = self.versions(identity)
        self.assertEqual(version["packet"][0]["body"], PROCEDURE)
        [attempt] = version["attempts"]
        restart, omitted = attempt["findings"]
        self.assertEqual(
            (restart["status"], omitted["status"]), ("supported", "missing")
        )
        self.assertEqual(
            version["rubric"][omitted["criterion"]]["passage"],
            "Verify that the status light turns green.",
        )
        self.assertEqual(version["rubric"][omitted["criterion"]]["source"], self.source)
        self.desk.practice_transcription(identity, 1)
        with self.assertRaisesRegex(ValueError, "Review"):
            self.assess(identity, "Check the status lamp is green.", reviewed=False)
        with self.assertRaisesRegex(ValueError, "unresolved"):
            self.assess(identity, "Check the status lamp is green.", retry=1, target=0)
        self.assertEqual(
            self.assess(
                identity,
                "Check the status lamp is green.",
                method="dictated",
                retry=1,
                target=1,
            ),
            2,
        )
        self.desk = Desk(self.root, mode="workspace")
        [version] = self.versions(identity)
        retry, original = version["attempts"]
        self.assertEqual(original["position"], 1)
        self.assertEqual(retry["answer"], "Check the status lamp is green.")
        self.assertEqual(retry["findings"][0]["status"], "supported")
        self.assertEqual(
            (retry["method"], retry["retry"], retry["target"]), ("dictated", 1, 1)
        )
        self.assertTrue(version["can_attempt"])

    def test_question_and_answer_uncertainty_remain_visible(self):
        no_answer = self.propose(
            question="How long do I wait after restarting the equipment?"
        )
        self.assertIn("do not establish an answer", no_answer["issue"])
        self.assertEqual(no_answer["rubric"], [])
        self.assertIn(
            "Replace the question",
            self.propose(question="What voltage powers the motor?")["issue"],
        )
        identity = self.save()
        self.assess(
            identity, "Restart the equipment. Check that the status light is red."
        )
        self.assess(
            identity,
            "Restart the equipment and do not check that the status light is green.",
        )
        self.assess(identity, "Maybe restart the equipment. Tap the control panel.")
        [version] = self.versions(identity)
        ambiguous, negated, red = version["attempts"]
        self.assertEqual(
            [row["status"] for row in red["findings"]], ["supported", "inaccurate"]
        )
        self.assertEqual(
            [row["status"] for row in negated["findings"]], ["supported", "inaccurate"]
        )
        self.assertEqual(
            [row["status"] for row in ambiguous["findings"]], ["unresolved", "missing"]
        )
        self.assertEqual(
            ambiguous["unresolved_answer_passages"], ["Tap the control panel."]
        )

    def test_new_source_and_criteria_have_their_own_comparison_version(self):
        identity = self.save()
        self.assess(identity, "Restart the equipment.")
        old = self.propose()
        load(self.desk, PROCEDURE.replace("green", "blue"))
        with self.assertRaisesRegex(ValueError, "material changed"):
            self.save(identity, 1, digests=[old["packet"][0]["digest"]])
        [previous] = self.versions(identity)
        self.assertEqual(previous["packet"][0]["availability"], "updated")
        self.assertIn("green", previous["packet"][0]["body"])
        self.save(identity, 1, criteria=[1])
        current, previous = self.versions(identity)
        self.assertEqual((current["revision"], previous["revision"]), (2, 1))
        self.assertEqual(len(current["attempts"]), 0)
        self.assertEqual(len(previous["attempts"]), 1)
        self.assertIn("blue", current["rubric"][0]["passage"])
        with self.assertRaisesRegex(ValueError, "this version"):
            self.assess(
                identity,
                "Check the status lamp is green.",
                revision=2,
                retry=1,
                target=1,
            )
        with self.desk.tx(write=True) as db:
            self.desk.vault.configure_policy(db, [], None)
        current, _ = self.versions(identity)
        self.assertFalse(current["can_attempt"])
        self.assertNotIn("body", current["packet"][0])
        self.assertNotIn("passage", current["rubric"][0])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.assess(identity, "Check the status lamp is blue.", revision=2)
