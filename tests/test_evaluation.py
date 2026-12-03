"""Measure PRD baselines only for observable jobs and review decisions."""

import json
import sqlite3
import unittest

from evaluation import readout


class Measurements(unittest.TestCase):
    def test_denominators_exclude_unrated_and_unmeasured_legacy_work(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(
            "create table jobs(id,kind,stage,created,data); create table edits(id,job,before);"
        )
        self.assertIsNone(readout(db)["offline_completion"]["rate"])
        for i, (stage, details) in enumerate(
            [
                (
                    "approved",
                    {
                        "body": "Hello there",
                        "first_review_body": "Hello there",
                        "context_complete": True,
                        "offline_requested": True,
                        "offline_completed": True,
                    },
                ),
                (
                    "approved",
                    {
                        "body": "Changed completely",
                        "first_review_body": "First draft",
                        "context_complete": False,
                    },
                ),
                ("rejected", {"offline_requested": True, "offline_completed": False}),
                ("ready", {"offline_requested": True, "offline_completed": False}),
            ]
        ):
            details["trace"] = [{"stage": "ready", "time": "2026-01-01T00:00:05+00:00"}]
            db.execute(
                "insert into jobs values(?, 'email', ?, '2026-01-01T00:00:00+00:00', ?)",
                (i, stage, json.dumps(details)),
            )
        result = readout(db)
        for metric in ("offline_completion", "light_edit_acceptance"):
            self.assertEqual(
                (result[metric]["numerator"], result[metric]["denominator"]), (1, 3)
            )
        self.assertEqual(result["context_hit_rate"]["rate"], 0.5)
        self.assertEqual(result["edit_size"]["rate"], 0.5)
        self.assertEqual(result["time_to_ready"]["email"]["median_seconds"], 5)
