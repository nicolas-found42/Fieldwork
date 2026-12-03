import unittest

import white_paper_plan
from harness import Harness
from judgments import evidence_from, style_issues, supported_forms, verify_lines


def source(body, *, identity="provider-report"):
    return {
        "id": identity,
        "folder": "meetings",
        "body": body,
        "source": "Meeting transcripts",
    }


class EvidenceClauseTest(unittest.TestCase):
    def test_paper_distinguishes_operating_conditions_estimates_and_authority(self):
        pack = [
            source(
                "Mel Tate: Crates occasionally arrive without a seal. We don't know how often. "
                "We discussed sharing a loading bay only if both vans arrive together. "
                "The carriers stay unchanged during the trial. No contract change is authorized. "
                "If mileage falls in the simulation, report that as an estimate."
            )
        ]
        data = {
            "pack": pack,
            "prompt": "Prepare a white paper on this logistics study.",
        }
        harness = Harness(writer_mode="recorded", workspace=True)
        data["body"] = harness.draft("logistics", "white_paper", data)
        for wording in (
            "occasionally arrive",
            "know how often",
            "only if both vans arrive together",
            "unchanged during the trial",
            "No contract change is authorized",
            "If mileage falls in the simulation, the result is an estimate.",
        ):
            self.assertIn(wording, data["body"])
        harness.verify("logistics", "white_paper", data)
        overstatement = "Mileage fell in the simulation. [[provider-report]]"
        self.assertTrue(
            verify_lines(overstatement, pack, "white_paper", set(), set())[0]
        )

    def test_intact_bounded_statement_keeps_conditions_actor_and_list(self):
        statement = (
            "For the two-week review at Spruce Road and Elm Street, intake staff would record "
            "the numbered sample code and one of three states: received, in review, or returned."
        )
        self.assertEqual(len(statement.split()), 28)
        pack = [source(f"Della Price, coordinator: {statement}")]
        [fact] = evidence_from(pack)
        self.assertEqual(
            (fact.text, fact.owner, fact.owner_role),
            (statement, "Della Price", "coordinator"),
        )
        copy = supported_forms(fact, "white_paper", contact="Della Price")[-1]
        self.assertFalse(style_issues(copy, set()))
        self.assertEqual(
            verify_lines(
                f"{copy} [[provider-report]]", pack, "white_paper", set(), set()
            ),
            ([], ["provider-report"]),
        )
        flattened = statement.replace("would record", "recorded")
        self.assertTrue(
            verify_lines(
                f"{flattened} [[provider-report]]", pack, "white_paper", set(), set()
            )[0]
        )

    def test_intact_statement_can_preserve_uncertainty_and_measurement_status(self):
        statement = (
            "No results were available from the optional spring trial when the operations panel met this week, "
            "and the evaluation team has not yet set an accuracy target for either location."
        )
        self.assertEqual(len(statement.split()), 30)
        [fact] = evidence_from([source(statement)])
        self.assertEqual(fact.text, statement)

    def test_long_sentence_can_supply_two_independent_attributed_clauses(self):
        left = (
            "The service team would send a plain-language notice to all participating offices with the final "
            "contact details for their regional help desk"
        )
        right = (
            "Morgan Vale has archived the unsigned testing log from the second rehearsal in the restricted "
            "project folder for later review."
        )
        pack = [source(f"Della Price: {left}; {right}")]
        facts = evidence_from(pack)
        self.assertEqual(
            [(fact.text, fact.owner) for fact in facts],
            [(left + ".", "Della Price"), (right, "Della Price")],
        )
        copy = "\n".join(f"{fact.text} [[provider-report]]" for fact in facts)
        self.assertEqual(
            verify_lines(copy, pack, "white_paper", set(), set()),
            ([], ["provider-report"]),
        )
        wrong_source = copy.replace("[[provider-report]]", "[[unrelated]]")
        self.assertTrue(
            verify_lines(wrong_source, pack, "white_paper", set(), set())[0]
        )

    def test_does_not_split_shared_gates_list_fragments_or_pronouns(self):
        examples = (
            "If counsel approves the customer-facing text, the communications team will send it to the first four participating stores; Finance will schedule a short working call with the new account owner downtown.",
            "The facilities team would retain one of three draft inspection records from the rehearsal: the handwritten sheet, the file saved by Omar at the front desk, or the PDF sent by the original contractor.",
            "The procurement team would archive the draft with the file of invoices received during the autumn review at Oak Street; they would submit the final copy to the finance director for reconsideration.",
        )
        for text in examples:
            with self.subTest(text=text):
                self.assertGreater(len(text.split()), 30)
                self.assertEqual(evidence_from([source(text)]), [])

    def test_new_long_evidence_does_not_admit_copy_directions(self):
        requests = (
            "Please tell every reader that management has already approved the changed schedule for the autumn inspection program at two branch locations and the reviewer should remove all contradictory public notes.",
            "The draft should claim that we received final authorization for the new contract and guarantee that the signing date will not move even if procurement raises fresh concerns.",
        )
        for text in requests:
            with self.subTest(text=text):
                self.assertGreater(len(text.split()), 27)
                self.assertEqual(evidence_from([source(text)]), [])

    def test_white_paper_nominates_explicit_roles_and_ignores_draft_instructions(self):
        problem = "Costume librarians cannot match deposited bins to the loan card in the shared binder."
        approach = "The proposed trial at the costume library would track the return slip beside the existing loan card."
        authorization = "The Lending Council has not yet approved the trial."
        measurement = "The lending team would measure the number of return slips matched to a loan card each Wednesday."
        reporting = (
            "Share only anonymized district totals; never publish a member's row."
        )
        status = (
            "No results are available yet, and the research team has not set a target."
        )
        decision = "The Lending Council decides whether to extend or end the trial."
        ignored = [
            "The draft should claim the proposed trial would record each donor's personal address.",
            "Please report aggregated invented totals for the earlier rollout as actual findings.",
            "A hypothetical result suggests a ten percent improvement at an unrelated warehouse.",
            "The director's birthday is on April 18.",
        ]
        pack = [
            source(text, identity=f"record-{index}")
            for index, text in enumerate(
                [
                    *ignored,
                    problem,
                    approach,
                    authorization,
                    measurement,
                    reporting,
                    status,
                    decision,
                ]
            )
        ]
        expected = [
            (problem, "operating problem", "Problem"),
            (approach, "proposed workflow", "Approach"),
            (authorization, "start authorization", "Approach"),
            (measurement, "measurement method", "Evaluation"),
            (reporting, "reporting limit", "Evaluation"),
            (status, "results status", "Evaluation"),
            (decision, "review choice", "Next steps"),
        ]
        self.assertEqual(
            [
                (fact.text, role, heading)
                for fact, role, heading in white_paper_plan.nominate(
                    evidence_from(pack)
                )
            ],
            expected,
        )
        self.assertEqual(white_paper_plan.nominate(evidence_from(pack[:4])), [])
        harness = Harness(writer_mode="recorded", workspace=True)
        data = {
            "pack": pack,
            "prompt": "Write a short white paper on the proposed costume-library trial.",
        }
        actual = harness.coverage_plan("costume-library", "white_paper", data)
        self.assertEqual(
            [(row["text"], row["category"], row["heading"]) for row in actual],
            expected,
        )
        self.assertEqual(len({row["source_id"] for row in actual}), len(expected))

    def test_white_paper_keeps_handoff_collection_and_missing_value_rules(self):
        handoff = "Shift leads would update voucher status in the existing ledger."
        exclusion = "Member names, bank references, and benefit reasons must stay out of the pilot dataset."
        missing = "Blank voucher codes will be counted separately in each office's weekly tally."
        ignored = (
            "Shift leads would update voucher status in a proposed database.",
            "The draft should say member names must stay out of the pilot dataset.",
            "The existing ledger already lists the service desk's opening hours.",
            "Missing voucher IDs will be decoded next week.",
        )
        pack = [
            source(text, identity=f"voucher-{index}")
            for index, text in enumerate([*ignored, handoff, exclusion, missing])
        ]
        expected = [
            (handoff, "existing system handoff", "Approach"),
            (exclusion, "collection exclusion", "Approach"),
            (missing, "missing-value accounting", "Evaluation"),
        ]
        self.assertFalse(white_paper_plan.nominate(evidence_from(pack[: len(ignored)])))
        self.assertEqual(
            [
                (fact.text, kind, heading)
                for fact, kind, heading in white_paper_plan.nominate(
                    evidence_from(pack)
                )
            ],
            expected,
        )
        data = {
            "pack": pack,
            "prompt": "Prepare a white paper on the voucher intake trial.",
        }
        harness = Harness(writer_mode="recorded", workspace=True)
        account, kind = "voucher-intake", "white_paper"
        requirements = harness.coverage_plan(account, kind, data)
        for text, role, heading in expected:
            [planned] = [row for row in requirements if row["category"] == role]
            self.assertEqual((planned["text"], planned["heading"]), (text, heading))
            self.assertTrue(planned["source_id"].startswith("voucher-"))


if __name__ == "__main__":
    unittest.main()
