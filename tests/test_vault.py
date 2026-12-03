import socket
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from followup_writer import eligible_body
from local_folder_connector import FolderConnector, markdown_fields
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


class Provider:
    simulated = False

    def __init__(self, name, epoch="first"):
        self.name = name
        self.connection = epoch
        self.changes = []
        self.requests = []
        self.error = None

    def status(self):
        return "connected" if self.connection else "disconnected"

    def epoch(self):
        return self.connection

    def pull(self, remote, cursor):
        self.requests.append(cursor)
        if self.error:
            raise self.error
        changes = [
            {"source_connection_id": self.connection, **change}
            for change in self.changes
        ]
        return Pull(changes, {"page": len(self.requests), "epoch": self.connection})


def customer_record(identity, **fields):
    return {
        "source_id": identity,
        "folder": "docs",
        "title": "Roadmap notes",
        "body": "The customers are collecting their shipping requirements.",
        **fields,
    }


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

    def live_vault(self, *adapters):
        self.vault = Vault(self.vault.root, adapters, include_fixtures=False)
        self.vault.embeddings = None
        return self.vault

    def test_live_sources_sync_without_fixture_rows_and_isolate_connection_changes(
        self,
    ):
        gmail, calendar = Provider("Gmail"), Provider("Google Calendar")
        self.live_vault(gmail, calendar)
        gmail.changes = [
            customer_record(
                "same-id",
                folder="email",
                org="Old Company",
                body="Bring the orange folder.",
            ),
            customer_record("newsletter", folder="email", classification="newsletter"),
        ]
        calendar.changes = [customer_record("same-id", folder="meetings")]
        self.assertEqual(self.vault.seed(self.db, self.remote, False), 0)
        self.assertEqual(gmail.requests, [])
        self.assertEqual(self.vault.accounts(self.db), {})
        self.assertEqual(self.vault.sync(self.db, self.remote), 2)
        provider_rows = [
            row for row in self.evidence().values() if row["authority"] == "provider"
        ]
        self.assertEqual(
            {row["source"] for row in provider_rows}, {"Gmail", "Google Calendar"}
        )
        self.assertEqual({row["source_id"] for row in provider_rows}, {"same-id"})
        old_mail = next(row for row in provider_rows if row["source"] == "Gmail")
        markdown = self.vault.root / old_mail["note_path"]
        manual = markdown.read_text() + "\nKeep these handwritten labels.\n"
        markdown.write_text(manual)

        old_plan = self.vault.plan_sync(self.db)
        old_result = self.vault.fetch_sync(old_plan, self.remote)
        gmail.connection = "next"
        self.assertNotIn(old_mail["id"], self.evidence())
        self.assertEqual(markdown.read_text(), manual)
        self.assertNotIn(
            "Old Company", {row["org"] for row in self.vault.accounts(self.db).values()}
        )
        self.assertEqual(self.vault.apply_sync(self.db, old_plan, old_result), 0)

        gmail.changes = [
            {"source_id": "same-id", "source_connection_id": "first", "deleted": True},
            customer_record(
                "same-id", org="New Company", body="Bring the green folder."
            ),
        ]
        self.vault.sync(self.db, self.remote)
        after = self.evidence()
        new_mail = next(row for row in after.values() if row["source"] == "Gmail")
        self.assertNotEqual(new_mail["id"], old_mail["id"])
        self.assertEqual(new_mail["version"], 1)
        self.assertEqual(markdown.read_text(), manual)
        annotation = after["local:" + old_mail["note_path"]]
        self.assertEqual(annotation["body"], "Keep these handwritten labels.")
        self.assertNotIn(
            "orange folder", "\n".join(row["body"] for row in after.values())
        )

    def test_sync_stages_are_cursor_guarded_and_isolate_malformed_provider_batches(
        self,
    ):
        gmail, calendar = Provider("Gmail"), Provider("Google Calendar")
        self.live_vault(gmail, calendar)
        gmail.changes = [customer_record("gmail-1")]
        calendar.changes = [customer_record("calendar-1")]
        stale = self.vault.plan_sync(self.db)
        late_result = self.vault.fetch_sync(stale, self.remote)
        latest = self.vault.plan_sync(self.db)
        result = self.vault.fetch_sync(latest, self.remote)
        self.assertEqual(self.vault.apply_sync(self.db, latest, result), 2)
        self.assertEqual(self.vault.apply_sync(self.db, stale, late_result), 0)
        cursors = {row["name"]: row["cursor"] for row in self.vault.sources(self.db)}
        gmail.changes = [
            customer_record("new-only-if-complete"),
            customer_record("invalid", body=2),
        ]
        calendar.changes = [customer_record("calendar-1", body="The meeting moved.")]
        self.assertEqual(self.vault.sync(self.db, self.remote), 1)
        after = {row["name"]: row for row in self.vault.sources(self.db)}
        self.assertEqual(after["Gmail"]["cursor"], cursors["Gmail"])
        self.assertEqual(after["Gmail"]["status"], "error")
        self.assertEqual(after["Google Calendar"]["status"], "connected")
        self.assertNotIn(
            "new-only-if-complete",
            {row.get("source_id") for row in self.evidence().values()},
        )
        calendar_row = next(
            row
            for row in self.evidence().values()
            if row.get("source_id") == "calendar-1"
        )
        self.assertEqual(
            (calendar_row["body"], calendar_row["version"]), ("The meeting moved.", 2)
        )

    def test_provider_replays_cannot_move_a_record_back_and_tombstones_keep_its_identity(
        self,
    ):
        calendar = Provider("Google Calendar")
        self.live_vault(calendar)
        original = customer_record(
            "event",
            folder="meetings",
            body="The session is on Thursday.",
            modified_at="2026-05-06T10:00:00+00:00",
        )
        calendar.changes = [original]
        self.assertEqual(self.vault.sync(self.db, self.remote), 1)
        first = next(
            row for row in self.evidence().values() if row.get("source_id") == "event"
        )
        calendar.changes = [
            dict(
                original,
                body="The session is on Monday.",
                modified_at="2026-05-05T10:00:00+00:00",
            )
        ]
        self.assertEqual(self.vault.sync(self.db, self.remote), 0)
        self.assertEqual(self.evidence()[first["id"]]["body"], original["body"])
        calendar.changes = [{"source_id": "event", "deleted": True}]
        self.assertEqual(self.vault.sync(self.db, self.remote), 1)
        self.assertNotIn(first["id"], self.evidence())
        calendar.changes = [
            dict(
                original,
                body="The session is on Friday.",
                modified_at="2026-05-07T10:00:00+00:00",
            )
        ]
        self.assertEqual(self.vault.sync(self.db, self.remote), 1)
        self.assertEqual(self.evidence()[first["id"]]["version"], 2)

    def test_live_identity_resolution_merges_scoped_aliases_and_preserves_distinct_namesakes(
        self,
    ):
        hubspot, calendar = Provider("HubSpot"), Provider("Google Calendar")
        self.live_vault(hubspot, calendar)
        hubspot.changes = [
            customer_record(
                "crm:opportunity",
                org="Harbor Equipment",
                domain="harbor.example",
                person="Amara Ito",
                email="amara@harbor.example",
                deal="New facility",
                deal_id="deal:123",
            ),
            customer_record(
                "crm:separate",
                org="Lantern Tooling",
                domain="lantern.example",
                person="Amara Ito",
                email="amara@lantern.example",
            ),
        ]
        calendar.changes = [
            customer_record(
                "calendar:appointment",
                org="Harbor Equip.",
                domain="harbor.example",
                person="A. Ito",
                email="amara@harbor.example",
                deal="New facility",
            ),
            customer_record(
                "calendar:followup",
                org="Harbor Equipment",
                person="Amara Ito",
                deal="New facility",
            ),
        ]
        self.assertEqual(self.vault.sync(self.db, self.remote), 4)
        accounts = self.vault.accounts(self.db)
        self.assertEqual(
            {row["org"] for row in accounts.values()},
            {"Harbor Equipment", "Lantern Tooling"},
        )
        harbor = next(
            key for key, row in accounts.items() if row["org"] == "Harbor Equipment"
        )
        people = [
            row for row in self.vault.entities(self.db) if row["kind"] == "person"
        ]
        self.assertEqual(
            {row["email"] for row in people},
            {"amara@harbor.example", "amara@lantern.example"},
        )
        self.assertEqual(len(people), 2)
        self.assertEqual(
            len(
                [
                    row
                    for row in self.vault.entities(self.db, harbor)
                    if row["kind"] == "deal"
                ]
            ),
            1,
        )
        harbor_contact = next(
            row for row in people if row["email"] == "amara@harbor.example"
        )
        self.assertIn("A. Ito", {harbor_contact["title"], *harbor_contact["aliases"]})
        self.assertEqual(harbor_contact["record_count"], 3)
        self.assertIn("[[docs/", harbor_contact["body"])
        self.assertEqual(self.vault.ensure_account(self.db, "harbor equipment"), harbor)
        standalone = self.vault.ensure_account(self.db, "A future account")
        self.assertIn(standalone, self.vault.accounts(self.db))

    def test_local_folders_sync_offline_move_mount_and_delete(self):
        documents = self.root / "documents"
        documents.mkdir()
        paths = [str(documents)]
        self.live_vault(FolderConnector(lambda: paths, exclude=(self.vault.root,)))
        note = documents / "Target plan.md"
        note.write_text(
            "---\norg: North Forest\n---\n# Target plan\n\nUse the cedar handle."
        )
        self.assertEqual(self.vault.seed(self.db, self.remote, False), 1)
        imported = next(
            row for row in self.evidence().values() if row["source"] == "Local folders"
        )
        self.assertEqual(imported["body"], "Use the cedar handle.")
        self.assertTrue(imported["url"].startswith("file://"))
        self.assertEqual(self.vault.sync(self.db, self.remote, online=False), 0)
        note.write_text("# Target plan\n\nUse the birch handle.")
        self.assertEqual(self.vault.sync(self.db, self.remote, online=False), 1)
        self.assertEqual(self.evidence()[imported["id"]]["version"], 2)

        documents.rename(self.root / "otherwise-mounted")
        self.assertEqual(self.vault.sync(self.db, self.remote, online=False), 0)
        self.assertEqual(self.vault.sources(self.db)[0]["status"], "error")
        self.assertIn(imported["id"], self.evidence())
        paths.clear()
        self.assertEqual(self.vault.sync(self.db, self.remote, online=False), 1)
        self.assertNotIn(imported["id"], self.evidence())
        self.assertEqual(self.vault.sources(self.db)[0]["status"], "setup required")

    def test_watched_markdown_reimports_privacy_metadata_with_unchanged_file_stats(
        self,
    ):
        directory = self.root / "documents"
        directory.mkdir()
        note = directory / "Inspection method.md"
        note.write_text(
            "---\nvisibility: public\naudience:\n  - partner\n  - Internal Only\n"
            "org: Harbor Equipment\n---\n# Inspection method\n\nA spare kit is available."
        )
        self.live_vault(FolderConnector([directory]))

        def legacy_decoder(content):
            title, body, metadata = markdown_fields(content)
            for key in ("visibility", "audience"):
                metadata.pop(key, None)
            return title, body, metadata

        with (
            patch("local_folder_connector.MARKDOWN_DECODER", 1),
            patch("local_folder_connector.markdown_fields", side_effect=legacy_decoder),
        ):
            self.assertEqual(self.vault.seed(self.db, self.remote, False), 1)
        previous = next(
            row for row in self.evidence().values() if row["source"] == "Local folders"
        )
        self.assertEqual(eligible_body(previous), "A spare kit is available.")
        self.assertEqual(self.vault.sync(self.db, self.remote, online=False), 1)
        current = self.evidence()[previous["id"]]
        self.assertEqual(
            (current["visibility"], current["audience"]), ("public", "internal-only")
        )
        self.assertEqual(current["body"], previous["body"])
        self.assertEqual(eligible_body(current), "")
        self.assertIn(
            'audience: "internal-only"',
            (self.vault.root / current["note_path"]).read_text(),
        )

    def test_authored_and_projected_privacy_cannot_relax_provider_restrictions(self):
        drive = Provider("Google Drive")
        self.live_vault(drive)
        drive.changes = [
            customer_record(
                "restricted", visibility="restricted", org="Harbor Equipment"
            ),
            customer_record(
                "untagged",
                org="Harbor Equipment",
                body="The expansion plan is in the blue folder.",
            ),
        ]
        self.vault.sync(self.db, self.remote)
        records = {
            row.get("source_id"): row
            for row in self.evidence().values()
            if row["authority"] == "provider"
        }
        restricted = self.vault.root / records["restricted"]["note_path"]
        restricted.write_text(
            restricted.read_text().replace(
                'visibility: "restricted"', "visibility: public"
            )
            + "\nKeep the green inventory marks."
        )
        untagged = self.vault.root / records["untagged"]["note_path"]
        untagged.write_text(
            untagged.read_text().replace("---\n", "---\nvisibility: private\n", 1)
        )
        standalone = self.vault.root / "docs" / "Receiving details.md"
        standalone.write_text(
            "---\naudience: [partner, team only] # Sharing policy\n---\n"
            "# Receiving details\n\nThe side entrance opens first."
        )
        after = self.evidence()
        self.assertEqual(
            after[records["untagged"]["id"]]["body"], records["untagged"]["body"]
        )
        self.assertEqual(after[records["untagged"]["id"]]["visibility"], "private")
        restricted_id = records["restricted"]["id"]
        self.assertEqual(after[restricted_id]["visibility"], "restricted")
        self.assertEqual(
            after[f"annotation:{restricted_id}"]["body"],
            "Keep the green inventory marks.",
        )
        self.assertEqual(
            after[f"annotation:{restricted_id}"]["visibility"], "restricted"
        )
        self.assertTrue(
            all(
                not eligible_body(after[identity])
                for identity in (
                    restricted_id,
                    f"annotation:{restricted_id}",
                    records["untagged"]["id"],
                    "local:docs/Receiving details.md",
                )
            )
        )

    def test_unreadable_updated_pdf_preserves_cited_copy_until_extraction_recovers(
        self,
    ):
        documents = self.root / "documents"
        documents.mkdir()
        path = documents / "Pilot agreement.pdf"
        path.write_bytes(b"original")
        connector = FolderConnector([str(documents)])
        with patch(
            "local_folder_connector.read_document", return_value="First agreement"
        ):
            initial = connector.pull({}, {})
        path.write_bytes(b"replacement")
        with patch("local_folder_connector.read_document", return_value=""):
            partial = connector.pull({}, initial.cursor)
        self.assertEqual(partial.changes, [])
        self.assertEqual(partial.cursor["skipped_count"], 1)
        with (
            patch("local_folder_connector.time.time", return_value=10**10),
            patch(
                "local_folder_connector.read_document", return_value="Final agreement"
            ),
        ):
            recovered = connector.pull({}, partial.cursor)
        self.assertEqual(recovered.changes[0]["body"], "Final agreement")
        self.assertEqual(recovered.cursor["skipped_count"], 0)

    def test_embeddings_persist_only_new_or_changed_chunks_and_use_fts(self):
        self.live_vault()

        class Embeddings:
            def __init__(self):
                self.calls = []
                self.edition = "first"

            def revision(self):
                return self.edition

            def query(self, text, revision):
                return [1, 0]

            def embed(self, texts):
                self.calls.append(texts)
                return [[1, 0] if "flame" in text else [0, 1] for text in texts]

        self.vault.embeddings = embeddings = Embeddings()
        wood = self.vault.root / "docs/Fasteners.md"
        insulation = self.vault.root / "docs/Safety.md"
        wood.write_text("# Fasteners\n\nUse brass screws for the door.")
        insulation.write_text("# Safety\n\nThe mineral wool is flame retardant.")
        self.assertEqual(
            [
                row["title"]
                for row in self.vault.search(
                    self.db, "Which materials resist catching fire?"
                )
            ],
            ["Safety"],
        )
        self.assertEqual(len(embeddings.calls[0]), 2)
        self.vault.search(self.db, "find fireproof material")
        self.assertEqual(len(embeddings.calls), 1)
        wood.write_text("# Fasteners\n\nUse steel screws.")
        self.vault.search(self.db, "find fireproof material")
        self.assertEqual(len(embeddings.calls[-1]), 1)
        self.assertIn("steel", embeddings.calls[-1][0])
        embeddings.edition = "second"
        self.vault.search(self.db, "find fireproof material")
        self.assertEqual(len(embeddings.calls[-1]), 2)
        self.assertEqual(
            self.db.execute(
                "select title from vault_fts where vault_fts match 'steel'"
            ).fetchall(),
            [("Fasteners",)],
        )


if __name__ == "__main__":
    unittest.main()
