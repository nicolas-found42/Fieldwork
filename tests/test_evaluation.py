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

    def test_followup_rates_exclude_other_outputs_and_count_rejections(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(
            "create table jobs(id,kind,stage,created,data); create table edits(id,job,before);"
        )
        self.assertIsNone(readout(db)["followup_words_changed"]["rate"])
        rows = [
            (
                "email",
                "approved",
                "One two three four five. [[e1]]",
                "One two three four six.",
            ),
            ("email", "rejected", "", ""),
            (
                "deck",
                "approved",
                "many unchanged words on slides",
                "many unchanged words on slides",
            ),
        ]
        for i, (kind, stage, before, after) in enumerate(rows):
            db.execute(
                "insert into jobs values (?,?,?,?,?)",
                (
                    i,
                    kind,
                    stage,
                    "2026-01-01",
                    json.dumps({"first_review_body": before, "body": after}),
                ),
            )
        metrics = readout(db)
        self.assertEqual(
            metrics["followup_words_changed"],
            {"numerator": 1, "denominator": 5, "rate": 0.2},
        )
        self.assertEqual(
            metrics["followup_light_acceptance"],
            {"numerator": 0, "denominator": 2, "rate": 0.0},
        )
