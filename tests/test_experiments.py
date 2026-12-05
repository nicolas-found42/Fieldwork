import tempfile
import unittest
from pathlib import Path

from desk import Desk


class ExperimentTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.desk = Desk(self.workspace, mode="workspace")
        self.plan = {
            "hypothesis": "The checklist reduces missing fields.",
            "method": "Count missing fields in comparable cases.",
            "baseline_strategy": "Use the last two comparable cases.",
            "measure": "Missing fields",
            "units": "fields",
            "planned_observations": "Two observations in each group.",
            "planned_start": "2026-12-05",
            "planned_end": "2026-12-09",
            "direction": "decrease",
            "minimum_change": "2",
            "baseline_count": "2",
            "intervention_count": "2",
        }
        saved = self.desk.experiment_action(
            {
                "action": "save_experiment_plan",
                "data": {"title": "Checklist trial", "plan": self.plan},
            }
        )
        self.id = saved["id"]

    def current(self, revision=None):
        return self.desk.experiment_records(self.id, revision=revision)

    def act(self, action, fields=None, revision=None):
        self.desk.experiment_action(
            {
                "action": action,
                "id": self.id,
                "revision": self.current()["revision"]
                if revision is None
                else revision,
                "data": fields or {},
            }
        )
        return self.current()

    def add(self, group, value, **extra):
        return self.act(
            "save_experiment_observation",
            {
                "group": group,
                "value": str(value),
                "units": "fields",
                "confirmed": True,
                **extra,
            },
        )

    def assess(self, version=1):
        return self.act(
            "save_experiment_assessment",
            {
                "assessment_plan": version,
                "activity_confirmed": True,
                "conclusion": "",
            },
        )

    def complete(self):
        for group, values in (
            ("baseline", ("10", "14")),
            ("intervention", ("8", "10")),
        ):
            for value in values:
                self.add(group, value)
        return self.assess()

    def test_plan_and_observation_amendments_keep_prior_versions(self):
        self.assertEqual(self.desk.state()["accounts"], {})
        initial = self.current()
        self.assertFalse(initial["plans"][0]["observations_on_file"])
        self.assertEqual(initial["assessment"]["outcome"], "inconclusive")
        self.assertIn(
            "The intervention is still marked as planned.",
            initial["assessment"]["limits"],
        )
        completed = self.complete()
        self.assertEqual(completed["assessment"]["means"]["baseline"]["exact"], "12")
        self.assertEqual(completed["assessment"]["means"]["intervention"]["exact"], "9")
        self.assertEqual(completed["assessment"]["change"]["exact"], "-3")
        self.assertEqual(completed["assessment"]["outcome"], "met")
        self.assertEqual(len(completed["assessment"]["used"]["baseline"]), 2)
        self.assertEqual(completed["observations"][0]["date"], "")
        reviewed = self.act("review_experiment")
        self.assertEqual(reviewed["reviewed"]["outcome"], "met")
        self.assertEqual(reviewed["reviewed"]["plan_version"], 1)
        amended = self.act(
            "save_experiment_plan",
            {
                "title": "Checklist trial",
                "plan": {**self.plan, "minimum_change": "4"},
            },
        )
        self.assertTrue(amended["plans"][1]["observations_on_file"])
        self.assertEqual(amended["plans"][0]["plan"]["minimum_change"], "2")
        self.assertEqual(amended["assessment"]["outcome"], "not met")
        self.assertNotIn("reviewed", amended)
        self.assertEqual(self.assess(version=1)["assessment"]["outcome"], "met")
        self.desk = Desk(self.workspace, mode="workspace")
        self.assertEqual(
            self.current(reviewed["revision"])["reviewed"]["change"]["exact"], "-3"
        )
        self.assertEqual(self.current()["assessment_plan"], 1)

    def test_missing_and_inconsistent_measurements_are_never_zero(self):
        self.add("baseline", 0)
        self.add("baseline", "", date="2026-12-07")
        self.add("intervention", 1, units="minutes")
        self.add("intervention", 2, confirmed=False)
        result = self.assess()["assessment"]
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertEqual(result["means"]["baseline"]["exact"], "0")
        self.assertIsNone(result["means"]["intervention"])
        self.assertIsNone(result["change"])
        self.assertEqual(
            [row["reason"] for row in result["excluded"]],
            [
                "Missing or invalid decimal measurement.",
                "Observation units differ from the plan.",
                "Observation unconfirmed.",
            ],
        )
        self.assertIn(
            "The baseline has 1 of 2 required observations.", result["limits"]
        )

    def test_removal_and_revision_conflicts_preserve_timing(self):
        before = self.add("baseline", 10)
        observation = before["observations"][0]
        corrected = self.act(
            "save_experiment_observation",
            {
                "id": observation["id"],
                "group": "baseline",
                "value": "12",
                "units": "fields",
                "confirmed": True,
                "notes": "Corrected after checking the tally.",
            },
        )
        self.assertEqual(corrected["observations"][0]["value"], "12")
        self.act("remove_experiment_observation", {"id": observation["id"]})
        changed = self.act(
            "save_experiment_plan",
            {
                "title": "Checklist trial",
                "plan": {**self.plan, "minimum_change": "5"},
            },
        )
        self.assertTrue(changed["plans"][-1]["observations_on_file"])
        self.assertEqual(
            self.current(before["revision"])["observations"], [observation]
        )
        with self.assertRaisesRegex(ValueError, "experiment changed"):
            self.act("review_experiment", revision=before["revision"])

    def test_threshold_uses_exact_values_and_changed_evidence_blocks_current_assessment(
        self,
    ):
        self.act(
            "save_experiment_plan",
            {
                "title": "Checklist trial",
                "plan": {
                    **self.plan,
                    "baseline_count": "3",
                    "intervention_count": "1",
                    "minimum_change": "0.03333333",
                },
            },
        )
        evidence_root = self.root / "evidence"
        evidence_root.mkdir()
        source = evidence_root / "Intervention observation.md"
        source.write_text(
            "# Observation\n\nThe operator recorded 0.3 missing fields on average.\n",
            encoding="utf-8",
        )
        self.desk.action(
            "configure_connection",
            {"source": "Local folders", "options": {"paths": [str(evidence_root)]}},
        )
        self.desk.sync_workspace(False)
        note = next(
            row
            for row in self.desk.state()["records"]
            if row["source"] == "Local folders"
        )
        for value in ("1", "0", "0"):
            self.add("baseline", value)
        self.add("intervention", "0.3", source=note["id"])
        outcome = self.assess(version=2)["assessment"]
        self.assertEqual(outcome["change"]["exact"], "-1/30")
        self.assertEqual(outcome["outcome"], "met")
        reviewed = self.act("review_experiment")
        source.write_text(
            "# Observation\n\nA new tally requires review.\n", encoding="utf-8"
        )
        self.desk.request_sync()
        self.desk.sync_workspace(False)
        refreshed = self.current()
        self.assertEqual(refreshed["reviewed"], reviewed["reviewed"])
        self.assertEqual(refreshed["assessment"]["outcome"], "inconclusive")
        self.assertIn(
            "Selected evidence is unavailable or has changed.",
            refreshed["assessment"]["limits"],
        )
        self.assertEqual(
            refreshed["observations"][-1]["source"]["availability"], "updated"
        )
        self.assertEqual(self.desk.state()["outbox"], [])
