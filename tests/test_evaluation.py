"""Measure PRD baselines only for observable jobs and review decisions."""

import json
import sqlite3
import unittest

from evaluation import (
    approved_edit_pairs,
    email_body,
    email_edit_count,
    readout,
    word_edits,
)


class Measurements(unittest.TestCase):
    def test_dashboard_edit_distance_matches_the_detailed_seller_audit(self):
        before = " ".join(["Open the pilot", "check the scope"] * 31)
        after = " ".join(["Open that pilot", "review the scope"] * 27)
        for left, right in [
            ("", after),
            (before, ""),
            (before, before),
            (before, after),
            (after, before),
            ("A repeated repeated claim. [[source-note]]", "A repeated claim again."),
        ]:
            detailed = word_edits(email_body(left), email_body(right))
            self.assertEqual(
                email_edit_count(left, right),
                (detailed["distance"], detailed["draft_words"]),
            )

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
                        "unsupported_claims": 0,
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
                (
                    "rejected",
                    {
                        "offline_requested": True,
                        "offline_completed": False,
                        "unsupported_claims": 2,
                    },
                ),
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
        self.assertEqual(
            result["unsupported_claims"], {"audited_drafts": 2, "count": 2}
        )
        self.assertEqual(result["context_rating_coverage"]["rate"], 2 / 3)
        self.assertEqual(result["targets"]["offline_completion"], "fail")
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

    def test_voice_learning_uses_only_the_final_approved_pair_from_the_same_account(
        self,
    ):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(
            "create table jobs(id,account,kind,stage,data); create table edits(id,job,before,after);"
        )
        jobs = [
            (1, "yard", "brief", "approved", {"body": "Final brief body."}),
            (
                2,
                "yard",
                "email",
                "approved",
                {
                    "body": "Final email body. [[review-note]]",
                    "first_review_body": "First draft.",
                },
            ),
            (3, "yard", "email", "rejected", {"body": "Never approved."}),
            (4, "other", "email", "approved", {"body": "Another account."}),
            (
                5,
                "yard",
                "email",
                "approved",
                {
                    "body": "Same prose. [[changed]]",
                    "first_review_body": "Same prose. [[original]]",
                },
            ),
        ]
        db.executemany(
            "insert into jobs values(?,?,?,?,?)",
            [(*fields, json.dumps(data)) for *fields, data in jobs],
        )
        db.executemany(
            "insert into edits values(?,?,?,?)",
            [
                (1, 2, "First draft.", "Intermediate edit."),
                (2, 2, "Intermediate edit.", "Final email body."),
                (3, 1, "---\nIgnored frontmatter.", "Canonical form."),
                (4, 1, "Original brief.", "Final brief body."),
                (5, 3, "Rejected draft.", "Never approved."),
                (6, 4, "Original other.", "Another account."),
                (7, 5, "Same prose. [[original]]", "Same prose. [[changed]]"),
            ],
        )
        self.assertEqual(
            approved_edit_pairs(db, "yard", "email"),
            [
                {
                    "before": "First draft.",
                    "after": "Final email body.",
                    "kind": "email",
                },
                {
                    "before": "Original brief.",
                    "after": "Final brief body.",
                    "kind": "brief",
                },
            ],
        )
