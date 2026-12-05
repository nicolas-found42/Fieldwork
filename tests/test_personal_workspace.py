"""Integration cases at the boundary between demo, personal data and connectivity."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from desk import Desk
from vault import frontmatter


class PersonalWorkspaceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")

    def test_review_distinguishes_hidden_connection_from_local_record_deletion(self):
        from golden_eval import import_snapshot

        account = import_snapshot(
            self.desk,
            [
                {
                    "source": "Gmail",
                    "title": "Print order",
                    "body": "The revised order covers two signs.",
                }
            ],
            "Pier Group",
            "Lena Day",
            "lena@pier.example",
        )
        with self.desk.tx() as db:
            old = next(
                record
                for record in self.desk.vault.evidence(db)
                if record["source"] == "Gmail"
            )
        desk = Desk(self.root, mode="workspace")
        data = {"legacy": False, "pack": [old]}
        with desk.tx(write=True) as db:
            [hidden] = desk.changed(db, {"account": account}, data)
            self.assertEqual(hidden["reason"], "unavailable")
            self.assertIn("current source connections", hidden["after"])
            self.assertNotIn("two signs", hidden["after"])
            db.execute("delete from records where id=?", (old["id"],))
            [removed] = desk.changed(db, {"account": account}, data)
            self.assertEqual(
                (removed["reason"], removed["after"]), ("deleted", "Deleted")
            )
            data["pack"] = [{**old, "authority": "derived", "id": "org-pier"}]
            [summary] = desk.changed(db, {"account": account}, data)
            self.assertIn("local summary", summary["after"])

    def test_fresh_workspace_has_real_sources_and_unscoped_notes(self):
        state = self.desk.state()
        self.assertEqual(state["accounts"], {})
        self.assertEqual(len(state["connections"]), 10)
        self.assertEqual(state["outbox"], [])
        self.assertFalse(state["settings"]["send_on_approve"])
        self.desk.action("session", {"active": True})
        self.desk.action(
            "request",
            {"prompt": "Publish the inspection checklist after review.", "note": True},
        )
        result = self.desk.action("request", {"prompt": "What's in the queue?"})
        self.assertEqual(result["response"]["kind"], "queue")
        self.assertTrue(
            any(row.get("note_kind") == "decision" for row in result["records"])
        )
        result = self.desk.action("request", {"prompt": "Draft an internal brief."})
        self.assertEqual(result["jobs"], [])
        self.assertIn("account", result["response"]["text"].lower())
        self.assertEqual(Desk(self.root).mode, "workspace")
        with self.assertRaisesRegex(ValueError, "separate"):
            Desk(self.root, mode="demo")

    def test_clear_drive_cache_requires_pause_and_preserves_other_sources(self):
        from golden_eval import import_snapshot

        import_snapshot(
            self.desk,
            [
                {
                    "source": "Google Drive",
                    "title": "Drive fixture",
                    "body": "Drive source text.",
                },
                {
                    "source": "Gmail",
                    "title": "Gmail fixture",
                    "body": "Gmail source text.",
                },
            ],
            "Pier Group",
            "Lena Day",
            "lena@pier.example",
        )
        with self.desk.tx() as db:
            paths = {
                row["source"]: self.desk.vault.root / path
                for row, path in self.desk.vault._raw_rows(db)
            }
        self.assertTrue(paths["Google Drive"].exists())
        with self.assertRaisesRegex(ValueError, "Pause sync"):
            self.desk.action("clear_drive_records", {"confirm": True})
        self.desk.action("connection", {"online": False})
        with self.assertRaisesRegex(ValueError, "confirm"):
            self.desk.action("clear_drive_records", {})
        state = self.desk.action("clear_drive_records", {"confirm": True})
        self.assertFalse(state["sync_enabled"])
        self.assertFalse(paths["Google Drive"].exists())
        self.assertTrue(paths["Gmail"].exists())
        source = next(row for row in state["sources"] if row["name"] == "Google Drive")
        self.assertEqual(source["cached_count"], 0)
        self.assertFalse(source["cursor"])

    def test_sync_fetch_does_not_hold_the_desk_or_apply_after_pause(self):
        fetch_started = threading.Event()
        release = threading.Event()
        errors = []

        def fetch(_plan, _remote, *, on_progress):
            on_progress(
                "Google Drive",
                phase="checking",
                backfill={"unit": "files", "total": 12, "checked": 3},
            )
            fetch_started.set()
            if not release.wait(5):
                raise TimeoutError("Sync was holding the desk.")
            return {}

        def sync():
            try:
                self.desk.sync_workspace(True)
            except Exception as exc:  # noqa: BLE001 - relay any worker failure to the test thread
                errors.append(exc)

        with (
            patch.object(self.desk.vault, "fetch_sync", side_effect=fetch),
            patch.object(self.desk.vault, "apply_sync") as apply,
        ):
            thread = threading.Thread(target=sync)
            thread.start()
            try:
                self.assertTrue(fetch_started.wait(5))
                self.assertEqual(
                    self.desk.state()["sync_progress"]["Google Drive"]["backfill"][
                        "checked"
                    ],
                    3,
                )
                self.assertTrue(
                    self.desk.action("session", {"active": True})["session"]
                )
                self.assertFalse(
                    self.desk.action("connection", {"online": False})["online"]
                )
                self.assertEqual(self.desk.state()["sync_progress"], {})
            finally:
                release.set()
                thread.join(5)
            self.assertEqual(errors, [])
            apply.assert_not_called()

    def test_retrieval_allows_new_session_input_and_discards_embeddings_after_policy_removal(
        self,
    ):
        documents = tempfile.TemporaryDirectory()
        self.addCleanup(documents.cleanup)
        note = Path(documents.name) / "Harbor inspection.md"
        note.write_text(
            "---\norg: Harbor Equipment\n---\n# Receiving checklist\n\n"
            "Inspect the first shipment before posting its receipt."
        )
        self.desk.action(
            "configure_connection",
            {
                "source": "Local folders",
                "options": {"paths": [documents.name]},
            },
        )
        self.desk.sync_workspace(False)
        account = next(iter(self.desk.state()["accounts"]))
        original = self.desk.action("session", {"active": True})["session"]
        queued = self.desk.action(
            "request",
            {
                "account": account,
                "prompt": "Draft an internal brief about the receiving checklist.",
            },
        )["jobs"][0]
        self.desk.tick()
        self.desk.tick()

        embedding_started = threading.Event()
        release = threading.Event()

        class DelayedEmbeddings:
            def revision(self):
                return "synthetic-embedding"

            def query(self, _query, _revision):
                return [1.0, 0.0]

            def embed(self, texts):
                embedding_started.set()
                if not release.wait(5):
                    raise TimeoutError("Embedding held the workflow lock.")
                return [[1.0, 0.0] for _ in texts]

        self.desk.vault.embeddings = DelayedEmbeddings()

        with ThreadPoolExecutor(max_workers=1) as executor:
            tick = executor.submit(self.desk.tick)
            try:
                self.assertTrue(embedding_started.wait(5))
                self.desk.action("session", {"active": False})
                second = self.desk.action("session", {"active": True})["session"]
                self.assertNotEqual(second, original)
                self.desk.action(
                    "request",
                    {
                        "note": True,
                        "prompt": "Reserve an extra morning for inspection.",
                    },
                )
                self.assertFalse(tick.done())
                self.desk.action("sync_policy", {"enabled_sources": []})
            finally:
                release.set()
            self.assertTrue(tick.result(5))
        with self.desk.tx() as db:
            self.assertEqual(self.desk.job(db, queued["id"])["stage"], "retrieving")
            self.assertEqual(
                db.execute("select count(*) from vault_dense").fetchone()[0], 0
            )
            message = db.execute(
                "select session,body from messages order by id desc limit 1"
            ).fetchone()
            self.assertEqual(
                tuple(message), (second, "Reserve an extra morning for inspection.")
            )

    def test_reranker_wait_allows_second_session_input_and_keeps_current_pack(self):
        self.check_reranker_wait(remove_evidence=False)

    def test_reranker_does_not_archive_a_prompt_after_its_evidence_disappears(self):
        self.check_reranker_wait(remove_evidence=True)

    def check_reranker_wait(self, *, remove_evidence):
        self.desk.vault.embeddings = None
        state = self.desk.action("add_account", {"label": "Harbor Equipment"})
        account = next(iter(state["accounts"]))
        notes = []
        for number in range(1, 5):
            note = self.desk.vault.root / "docs" / f"Inspection {number}.md"
            notes.append(note)
            note.write_text(
                frontmatter(account=account)
                + f"# Receiving inspection reference {number}\n\n"
                "Inspect the shipment before posting receipt."
            )
        self.desk.action("session", {"active": True})
        job = self.desk.action(
            "request",
            {
                "account": account,
                "prompt": "Draft an internal brief on the receiving inspection.",
            },
        )["jobs"][0]
        self.desk.tick()
        self.desk.tick()
        self.desk.harness.roles["retriever"] = "ollama:gemma4:26b"
        reranking = threading.Event()
        release = threading.Event()
        reranked_ids = []

        def generate(payload, **_options):
            self.assertEqual(payload["model"], "gemma4:26b")
            state = json.loads(payload["prompt"])
            reranked_ids.extend(row["id"] for row in reversed(state["candidates"]))
            reranking.set()
            if not release.wait(5):
                raise TimeoutError("Reranking held the workflow lock.")
            return json.dumps({"ids": reranked_ids})

        with (
            patch("harness.generate", side_effect=generate),
            patch.object(
                self.desk.harness.inference_archive,
                "record",
                wraps=self.desk.harness.inference_archive.record,
            ) as archive,
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            tick = executor.submit(self.desk.tick)
            try:
                self.assertTrue(reranking.wait(5))
                self.desk.action("session", {"active": False})
                self.desk.action("session", {"active": True})
                self.desk.action(
                    "request", {"note": True, "prompt": "Reserve an extra morning."}
                )
                self.assertFalse(tick.done())
                archive.assert_not_called()
                if remove_evidence:
                    notes[0].unlink()
            finally:
                release.set()
            self.assertTrue(tick.result(5))
            if remove_evidence:
                archive.assert_not_called()
            else:
                archive.assert_called_once()
        state = next(row for row in self.desk.state()["jobs"] if row["id"] == job["id"])
        if remove_evidence:
            self.assertEqual(state["stage"], "retrieving")
            self.assertFalse(state.get("pack"))
        else:
            self.assertEqual(state["stage"], "drafting")
            self.assertEqual([row["id"] for row in state["pack"]], reranked_ids)

    def test_visibility_only_note_edit_stales_an_existing_external_pack(self):
        self.desk.vault.embeddings = None
        state = self.desk.action("add_account", {"label": "Harbor Equipment"})
        account = next(iter(state["accounts"]))
        note = self.desk.vault.root / "docs" / "Inspection.md"
        markdown = (
            frontmatter(account=account) + "# Inspection checklist\n\n"
            "The second reviewer collects inspection tags."
        )
        note.write_text(markdown)
        self.desk.action("session", {"active": True})
        started = self.desk.action(
            "request",
            {
                "account": account,
                "prompt": "Draft a partner brief on the inspection checklist.",
            },
        )["jobs"][0]
        for _ in range(3):
            self.desk.tick()
        with self.desk.tx() as db:
            row = self.desk.job(db, started["id"])
            data = json.loads(row["data"])
            self.assertTrue(data["pack"])
            self.assertEqual(self.desk.changed(db, row, data), [])
        note.write_text(markdown.replace("---\n", "---\nvisibility: private\n", 1))
        with self.desk.tx() as db:
            changes = self.desk.changed(db, row, data)
            self.assertEqual(len(changes), 1)
            self.assertFalse(changes[0]["body_changed"])
            self.assertEqual(
                changes[0]["metadata"],
                [{"field": "visibility", "before": None, "after": "private"}],
            )
            evidence = self.desk.vault.search_evidence(db, account, "draft")
            self.assertEqual(
                self.desk.harness.customer_evidence(
                    "partner_brief", {"pack": evidence}
                ),
                [],
            )
            self.assertTrue(
                self.desk.harness.customer_evidence("brief", {"pack": evidence})
            )

    def test_disallowed_policy_cannot_be_reenabled_by_personal_settings(self):
        policy = {"enabled_sources": ["Local folders"], "retention_days": 30}
        desk = Desk(self.root, mode="workspace", managed_policy=lambda: policy)
        self.assertEqual(desk.state()["sync_policy"], policy)
        with self.assertRaisesRegex(ValueError, "administrator"):
            desk.action("sync_policy", {"enabled_sources": ["Gmail"]})
        desk.sync_workspace(False)
        self.assertFalse(desk.state()["online"])

    def test_legacy_demo_never_enables_live_delivery(self):
        with tempfile.TemporaryDirectory() as demo_dir:
            demo = Desk(demo_dir)
            with demo.tx(write=True) as db:
                db.execute("delete from settings where key='workspace_mode'")
            with self.assertRaisesRegex(ValueError, "retired demo workspace"):
                Desk(demo_dir, mode="workspace")
            legacy = Desk(demo_dir)
            self.assertEqual(legacy.mode, "demo")
            self.assertIsNone(legacy.deliveries)

    def test_approval_waits_for_new_replies_from_an_uncited_import(self):
        self.desk.sync_requested.clear()
        row = {"account": "harbor", "kind": "partner_brief", "stage": "ready"}
        data = {"title": "Trial brief", "pack": [{"source": "Local folders"}]}
        with (
            self.desk.tx(write=True) as db,
            patch.object(
                self.desk.vault,
                "sources",
                return_value=[
                    {"name": "Gmail", "status": "connected", "catching_up": True}
                ],
            ),
            self.assertRaisesRegex(ValueError, "Gmail is still importing"),
        ):
            self.desk.approve(db, row, data, {})


class ContextExcerptTest(unittest.TestCase):
    def test_change_outside_the_drafted_passage_is_located(self):
        from context_excerpt import block_fingerprints, changed_passage

        original = "a" * 2150 + "Delivery confirmed."
        current = original.replace("confirmed", "postponed")
        before, after = changed_passage(
            {"body": original[:130], "excerpt_start": 0},
            current,
            {"body_blocks": block_fingerprints(original)},
        )
        self.assertIn("outside", before)
        self.assertIn("Delivery postponed.", after)

    def test_late_query_match_includes_complete_speaker_turn(self):
        from context_excerpt import excerpt

        body = (
            "Sam: The shift reviewed its earlier notes.\n" * 140
            + "Mira: The inspection checklist is on hold.\nWe still need approval.\n"
            + "Sam: The group discussed unrelated items.\n" * 140
        )
        chosen, offset = excerpt(body, "inspection checklist", meeting=True, limit=190)
        self.assertLessEqual(len(chosen), 190)
        self.assertEqual(chosen, body[offset : offset + len(chosen)])
        self.assertIn(
            "Mira: The inspection checklist is on hold.\nWe still need approval.",
            chosen,
        )
        self.assertTrue(chosen.startswith(("Mira:", "Sam:")))
