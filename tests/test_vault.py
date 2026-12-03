import socket
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scenarios import CASES, source_records
from vault import Vault, frontmatter
from vault_sources import SOURCE_NAMES, Pull


class AlternateContact:
    name = "Directory"

    def pull(self, remote, cursor):
        if cursor:
            return Pull([], cursor)
        return Pull(
            [
                {
                    "id": "alternate-contact",
                    "source": self.name,
                    "version": 1,
                    "folder": "docs",
                    "title": "Contact record",
                    "body": "Jules P. receives operational briefing notes.",
                    "org": "Fenwick Supply",
                    "person": "Jules P.",
                    "email": "",
                }
            ],
            {"alternate-contact": 1},
        )


class VaultTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = sqlite3.connect(self.root / "desk.sqlite3")
        self.addCleanup(self.db.close)
        self.db.executescript(
            "create table records(id text primary key,version integer,path text,data text);"
            "create table projection(path text primary key,hash text);"
        )
        self.vault = Vault(self.root / "vault")
        self.vault.prepare(self.db)
        self.remote = dict.fromkeys(CASES, 0)
        guard = patch.object(
            socket.socket, "connect", side_effect=AssertionError("Outbound socket")
        )
        guard.start()
        self.addCleanup(guard.stop)

    def evidence(self, account=None):
        return {row["id"]: row for row in self.vault.evidence(self.db, account)}

    def test_seed_includes_all_sources_and_cursor_drops_noise(self):
        self.remote["fenwick"] = 1
        self.assertEqual(self.vault.seed(self.db, self.remote, False), 24)
        before = {row["name"]: row for row in self.vault.sources(self.db)}
        self.assertEqual(set(before), set(SOURCE_NAMES))
        self.assertEqual(before["Google Drive"]["count"], 6)
        self.assertTrue(all(row["status"] == "simulated" for row in before.values()))
        self.assertIn("digest", before["Gmail"]["cursor"])
        self.assertNotIn("digest", self.evidence())
        self.assertFalse((self.vault.root / "email/digest.md").exists())
        self.assertEqual(self.evidence()["fenwick-mail"]["version"], 1)
        self.assertEqual(self.vault.sync(self.db, self.remote), 2)
        self.assertEqual(self.vault.sync(self.db, self.remote), 0)
        after = {row["name"]: row for row in self.vault.sources(self.db)}
        self.assertEqual(
            {
                name
                for name in before
                if before[name]["cursor"] != after[name]["cursor"]
            },
            {"Gmail", "Meeting transcripts"},
        )
        self.assertEqual(self.evidence()["fenwick-call"]["version"], 2)

    def test_freshness_samples_only_observed_synthetic_source_changes(self):
        self.vault.seed(self.db, self.remote, False)
        self.assertTrue(
            all(row["freshness_seconds"] is None for row in self.vault.sources(self.db))
        )
        observed = (datetime.now(UTC) - timedelta(seconds=2)).isoformat()
        self.remote["fenwick"] = 1
        self.remote["_modified_at"] = {
            "Gmail": {"fenwick": observed},
            "Meeting transcripts": {"fenwick": observed},
        }
        self.assertEqual(self.vault.sync(self.db, self.remote), 2)
        samples = {row["name"]: row for row in self.vault.sources(self.db)}
        for provider in ("Gmail", "Meeting transcripts"):
            self.assertGreaterEqual(samples[provider]["freshness_seconds"], 2)
            self.assertIsNotNone(samples[provider]["freshness_measured_at"])
        self.assertIsNone(samples["Local folders"]["freshness_seconds"])
        self.assertEqual(self.vault.sync(self.db, self.remote), 0)
        after = {row["name"]: row for row in self.vault.sources(self.db)}
        self.assertEqual(samples, after)
        self.assertNotIn("modified_at", self.vault.fixture_records(self.db)[0])

    def test_fresh_fixture_payloads_keep_replay_shape(self):
        self.vault.seed(self.db, self.remote, False)
        expected = sorted(
            (row for row in source_records(self.remote) if row["id"] != "digest"),
            key=lambda row: row["id"],
        )
        self.assertEqual(self.vault.fixture_records(self.db), expected)

    def test_aliases_links_and_manual_merge(self):
        self.vault.adapters.append(AlternateContact())
        self.vault.seed(self.db, self.remote, False)
        people = [
            row
            for row in self.vault.entities(self.db, "fenwick")
            if row["kind"] == "person"
        ]
        self.assertEqual({row["title"] for row in people}, {"Jules Park", "Jules P."})
        primary = next(row for row in people if row["title"] == "Jules Park")
        alternate = next(row for row in people if row["title"] == "Jules P.")
        self.assertIn("J. Park", primary["aliases"])
        alternate_file = self.vault.root / alternate["note_path"]
        alternate_file.write_text(
            alternate_file.read_text() + "\nLikes a private pre-read.\n"
        )
        self.vault.merge(self.db, "person", primary["id"], alternate["id"])
        results = {row["id"]: row for row in self.vault.entities(self.db, "fenwick")}
        self.assertNotIn(alternate["id"], results)
        self.assertIn("Jules P.", results[primary["id"]]["aliases"])
        self.assertEqual(
            self.vault.accounts(self.db)["fenwick"]["contacts"],
            [{"person": "Jules Park", "email": "jules@fenwick.example"}],
        )
        self.assertIn(
            "[[people/Jules Park]]", self.evidence()["alternate-contact"]["links"]
        )
        self.assertIn(
            "[[deals/Warehouse trial]]", self.evidence()["fenwick-mail"]["links"]
        )
        self.assertIn("private pre-read", alternate_file.read_text())
        self.assertIn(
            "private pre-read",
            self.evidence()[f"local:{alternate['note_path']}"]["body"],
        )

    def test_reconnect_carries_current_provider_fact_and_only_the_human_edit(self):
        self.vault.seed(self.db, self.remote, False)
        mail = self.vault.root / "email/fenwick-mail.md"
        updated = mail.read_text() + "\nBring the silver notebook.\n"
        mail.write_text(updated)
        org = self.vault.root / "orgs/Fenwick Supply.md"
        org.write_text(org.read_text() + "\nReview the paused workstream privately.\n")
        self.remote["fenwick"] = 1
        self.vault.sync(self.db, self.remote)
        self.assertEqual(mail.read_text(), updated)
        records = self.evidence("fenwick")
        self.assertIn("day shift", records["fenwick-mail"]["body"])
        self.assertEqual(
            records["annotation:fenwick-mail"]["body"], "Bring the silver notebook."
        )
        self.assertEqual(
            records["annotation:fenwick-orgs"]["body"],
            "Review the paused workstream privately.",
        )
        shadow = self.vault.root / "_system/source-copies/email/fenwick-mail.md"
        self.assertIn("day shift", shadow.read_text())
        self.assertTrue(
            any(
                row["id"] == "annotation:fenwick-mail"
                for row in self.vault.search(self.db, "silver notebook", "fenwick")
            )
        )

    def test_hybrid_search_scopes_local_notes_and_ranks_graph_neighbors(self):
        self.vault.seed(self.db, self.remote, False)
        local = self.vault.root / "plans/Local preparation.md"
        local.write_text(
            "# Local preparation\n\nCollect the amber punchlist. [[orgs/Fenwick Supply]]"
        )
        self.assertEqual(
            [
                row["id"]
                for row in self.vault.search(self.db, "amber punchlist", "fenwick")
            ][:2],
            ["local:plans/Local preparation.md", "fenwick-orgs"],
        )
        self.assertNotIn("local:plans/Local preparation.md", self.evidence("larkspur"))
        semantic = self.vault.search(self.db, "appointment", "fenwick", limit=8)
        self.assertIn("fenwick-calendar", {row["id"] for row in semantic})
        self.assertTrue(all(row["account"] == "fenwick" for row in semantic))
        self.assertEqual(self.vault.search(self.db, "no-match-qxz-evx"), [])
        self.assertEqual(self.vault.search(self.db, "please show me"), [])
        self.assertTrue(self.vault.search(self.db, "", "fenwick"))
        expected = self.db.execute(
            "select identity,fingerprint from vault_index order by identity"
        ).fetchall()
        self.vault.search(self.db, "appointment", "fenwick", limit=8)
        self.assertEqual(
            self.db.execute(
                "select identity,fingerprint from vault_index order by identity"
            ).fetchall(),
            expected,
        )

    def test_draft_context_uses_decisions_but_excludes_pending_outputs_and_requests(
        self,
    ):
        self.vault.seed(self.db, self.remote, False)
        for folder, name, metadata in [
            ("sessions", "decision", {"note_kind": "decision"}),
            ("sessions", "transcript", {}),
            ("outputs", "draft", {}),
            ("outputs", "approved", {"approval": "approved"}),
        ]:
            path = self.vault.root / folder / (name + ".md")
            path.write_text(
                frontmatter(account="fenwick", source="Fieldwork", **metadata)
                + f"# {name}\n\nThe moonbeam notebook is ready."
            )
        results = self.vault.search(
            self.db, "moonbeam notebook", "fenwick", purpose="draft"
        )
        identities = {row["id"] for row in results}
        self.assertIn("local:sessions/decision.md", identities)
        self.assertIn("local:outputs/approved.md", identities)
        self.assertNotIn("local:sessions/transcript.md", identities)
        self.assertNotIn("local:outputs/draft.md", identities)
        prep = {
            row["id"]
            for row in self.vault.search(
                self.db, "moonbeam notebook", "fenwick", purpose="prep"
            )
        }
        self.assertEqual(prep, {"local:sessions/decision.md"})

    def test_policy_excludes_provider_notes_preserves_edit_and_pauses_cursor(self):
        self.vault.seed(self.db, self.remote, False)
        note = self.vault.root / "email/fenwick-mail.md"
        edited = note.read_text() + "\nKeep the handwritten checklist.\n"
        note.write_text(edited)
        enabled = [name for name in SOURCE_NAMES if name != "Gmail"]
        self.vault.configure_policy(self.db, enabled, 30)
        providers = {row["name"]: row for row in self.vault.sources(self.db)}
        self.assertEqual(providers["Gmail"]["status"], "paused")
        self.assertEqual(note.read_text(), edited)
        after = self.evidence()
        self.assertNotIn("fenwick-mail", after)
        self.assertNotIn("fenwick-plan", after)
        self.assertFalse((self.vault.root / "plans/fenwick-plan.md").exists())
        self.assertIn(
            "handwritten checklist", after["local:email/fenwick-mail.md"]["body"]
        )
        self.assertFalse(
            any(row["source"] == "Gmail" for row in self.vault.fixture_records(self.db))
        )
        self.remote["_providers"] = {"Gmail": {"fenwick": 1}}
        self.assertEqual(self.vault.sync(self.db, self.remote), 0)
        self.assertNotIn("fenwick-reply", self.evidence())
        self.vault.configure_policy(self.db, list(SOURCE_NAMES), None)
        self.assertNotIn("fenwick-reply", self.evidence())
        self.vault.sync(self.db, self.remote)
        self.assertIn("fenwick-reply", self.evidence())
        self.assertIn("fenwick-plan", self.evidence())
        self.assertEqual(note.read_text(), edited)

    def test_projection_and_index_do_not_follow_external_symlinks(self):
        self.vault.seed(self.db, self.remote, False)
        outside = self.root / "outside.md"
        outside.write_text("Do not read or replace this sentinel.")
        path = self.vault.root / "docs/outside.md"
        path.symlink_to(outside)
        self.assertNotIn("local:docs/outside.md", self.evidence())
        with self.assertRaisesRegex(ValueError, "within the vault"):
            self.vault.project(self.db, "docs/outside.md", "changed")
        self.assertEqual(outside.read_text(), "Do not read or replace this sentinel.")

    def test_imported_account_consume_staged_versions_only_after_sync(self):
        self.vault.seed(self.db, self.remote, False)
        form = {
            "org": "Lantern Foods",
            "person": "Noor Quinn",
            "email": "noor@lantern.example",
            "deal": "Warehouse tour",
            "source": "Gmail",
            "source_id": "thread-14",
            "title": "Tour request",
            "body": "The warehouse team asked for a tour itinerary.",
        }
        staged = self.vault.stage_record(self.db, self.remote, form)
        account = staged["account"]
        self.assertNotIn(account, self.vault.accounts(self.db))
        self.assertNotIn(staged["id"], self.evidence())
        self.assertEqual(
            self.vault.stage_record(self.db, self.remote, form)["version"], 1
        )
        self.assertEqual(self.vault.sync(self.db, self.remote), 1)
        self.assertIn(account, self.vault.accounts(self.db))
        self.assertEqual(
            self.vault.accounts(self.db)[account]["contacts"],
            [{"person": "Noor Quinn", "email": "noor@lantern.example"}],
        )
        self.assertIn(
            staged["id"],
            {row["id"] for row in self.vault.search(self.db, "itinerary", account)},
        )
        self.assertNotIn(staged["id"], self.evidence("fenwick"))
        update = self.vault.stage_record(
            self.db, self.remote, dict(form, body="The warehouse visit moved.")
        )
        self.assertEqual((update["id"], update["version"]), (staged["id"], 2))
        self.assertIn("itinerary", self.evidence()[staged["id"]]["body"])
        self.vault.sync(self.db, self.remote)
        self.assertIn("visit moved", self.evidence()[staged["id"]]["body"])
        self.assertIn(
            'source_id: "thread-14"',
            (self.vault.root / f"email/{staged['id']}.md").read_text(),
        )
        with self.assertRaisesRegex(ValueError, "another account"):
            self.vault.stage_record(
                self.db, self.remote, dict(form, org="Elsewhere Facilities")
            )


if __name__ == "__main__":
    unittest.main()
