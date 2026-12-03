import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_cloud_sources import MemoryKeychain

from cloud_http import ProviderError
from cloud_sources import DRAGON_URL, CloudConnections
from desk import Desk
from dragon_workspace_export import DragonExportError, read_workspace_export

SOURCE = "Taming the Dragon"


def export_task(identity, title, **extra):
    return {
        "id": identity,
        "data": {
            "id": identity,
            "title": title,
            "status": "done",
            "createdAt": "2026-04-01T16:00:00.000Z",
            "rank": 34,
            "source": "manual",
            **extra,
        },
    }


def export_project(identity, name):
    return {
        "id": identity,
        "data": {
            "id": identity,
            "name": name,
            "status": "active",
            "createdAt": "2026-03-02T16:00:00.000Z",
            "outcome": "Agree on the rollout.",
        },
    }


class DragonMcpFixture:
    def __init__(self):
        self.visible = {"tasks": [], "projects": []}
        self.records = {}
        self.calls = []
        self.missing_endpoint = False

    def __call__(self, url, **kwargs):
        if url != DRAGON_URL:
            raise AssertionError("Unexpected provider")
        params = kwargs["payload"]["params"]
        name = params["name"]
        self.calls.append(name)
        kind, action = name.split("_")
        if action == "list":
            data = {kind: self.visible[kind]}
            missing = False
        else:
            if self.missing_endpoint:
                raise ProviderError("Provider returned HTTP 404.", 404)
            data = self.records.get((kind, params["arguments"]["id"]))
            missing = data is None
            if missing:
                data = {"error": {"code": "not_found"}}
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "isError": missing,
                "content": [{"type": "text", "text": json.dumps(data)}],
            },
        }


class DragonWorkspaceExportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.export = self.folder / "Tasks from spring.json"
        self.mcp = DragonMcpFixture()
        self.keychain = MemoryKeychain()
        self.cloud = CloudConnections(
            self.folder / "app", keychain=self.keychain, http=self.mcp
        )
        self.cloud.configure("dragon", {"token": "synthetic-token"})
        self.adapter = self.cloud.adapters()[SOURCE]

    def write(self, tasks=(), projects=()):
        self.export.write_text(
            json.dumps({"tasks": list(tasks), "projects": list(projects)})
        )

    def select(self, *, confirmation=True):
        return self.cloud.configure(
            "dragon",
            {
                "export_path": str(self.export),
                "export_confirmation": confirmation,
            },
        )

    def test_authentication_and_file_shape_are_explicit(self):
        self.write([export_task("t01", "Publish timeline")])
        with self.assertRaisesRegex(ValueError, "Confirm this export"):
            self.select(confirmation=False)
        self.assertFalse(self.cloud.dragon_export())
        unsigned = CloudConnections(self.folder / "unsigned", keychain=self.keychain)
        with self.assertRaisesRegex(ValueError, "Save the Dragon connection"):
            unsigned.configure(
                "dragon", {"export_path": str(self.export), "export_confirmation": True}
            )
        self.export.write_text(json.dumps({"tasks": [], "projects": [], "private": []}))
        with self.assertRaisesRegex(DragonExportError, "containing tasks and projects"):
            self.select()
        self.write([export_task("one", "Task A"), export_task("one", "Task B")])
        with self.assertRaisesRegex(DragonExportError, "duplicate record IDs"):
            self.select()

    def test_offline_load_uses_canonical_ids_and_supported_data_only(self):
        self.write(
            [
                export_task(
                    "t01",
                    "Publish timeline",
                    notes="Confirm dates with Morgan.",
                    steps=[{"text": "Read the brief", "done": True}],
                    owner="unexposed",
                )
            ],
            [export_project("p01", "Plan a pilot")],
        )
        selected = self.select()
        self.assertEqual(selected["export_path"], str(self.export))
        self.assertNotIn("digest", selected)
        self.assertNotIn("export_confirmation", selected)
        self.assertTrue(self.adapter.offline_pending({}))
        result = self.adapter.pull_offline({})
        self.assertFalse(self.mcp.calls)
        by_id = {row["source_id"]: row for row in result.changes}
        self.assertEqual(set(by_id), {"tasks/t01", "projects/p01"})
        self.assertIn("- [x] Read the brief", by_id["tasks/t01"]["body"])
        self.assertNotIn("unexposed", json.dumps(by_id))
        self.assertEqual(
            by_id["projects/p01"]["source_connection_id"],
            self.cloud.options("dragon")["connection_id"],
        )
        self.assertFalse(self.adapter.offline_pending(result.cursor))

    def test_file_replaced_after_attestation_requires_reselection(self):
        self.write([export_task("t01", "Initial archive")])
        self.select()
        self.write([export_task("foreign", "Different workspace file")])
        with self.assertRaisesRegex(DragonExportError, "Confirm the file"):
            self.adapter.pull_offline({})
        self.assertFalse(self.mcp.calls)

    def test_account_switch_discards_binding_and_never_reads_old_snapshot(self):
        self.write([export_task("t01", "Initial archive")])
        original = self.select()
        previous = self.adapter.pull_offline({})
        current = self.cloud.configure(
            "dragon", {"token": "updated-token", "export_path": str(self.export)}
        )
        self.assertNotEqual(current["connection_id"], original["connection_id"])
        self.assertNotIn("export_path", current)
        self.assertFalse(self.adapter.offline_pending(previous.cursor))

    def test_missing_from_bounded_list_is_not_deletion_and_live_replaces_snapshot(self):
        self.write(
            [export_task("t01", "Archived title")],
            [export_project("p01", "Old project")],
        )
        self.select()
        snapshot = self.adapter.pull_offline({})
        self.mcp.records[("tasks", "t01")] = {
            "id": "t01",
            "title": "Current task wording",
            "updatedAt": "2026-07-01T10:00:00Z",
        }
        self.mcp.records[("projects", "p01")] = {
            "id": "p01",
            "name": "Current project wording",
            "updatedAt": "2026-07-02T10:00:00Z",
        }
        # Neither record appears in the bounded list. The authenticated get is authoritative.
        live = self.adapter.pull({}, snapshot.cursor)
        self.assertEqual(
            {row["source_id"]: row["title"] for row in live.changes},
            {
                "tasks/t01": "Current task wording",
                "projects/p01": "Current project wording",
            },
        )
        self.assertFalse(live.cursor["state"]["export_review"])
        self.assertEqual(
            set(snapshot.cursor["inventory"]), set(live.cursor["inventory"])
        )
        self.write([export_task("t01", "Uploaded history must not replace live data")])
        self.select()
        self.assertEqual(self.adapter.pull_offline(live.cursor).changes, [])

    def test_confirmed_deleted_records_stay_deleted_across_new_export_and_replay(self):
        self.write(
            [export_task("t1", "Historical task")],
            [export_project("p1", "Historical project")],
        )
        self.select()
        history = self.adapter.pull_offline({})
        self.mcp.missing_endpoint = True
        with self.assertRaisesRegex(ProviderError, "Provider returned HTTP 404"):
            self.adapter.pull({}, history.cursor)
        self.assertFalse(history.cursor["state"].get("dragon_deleted"))
        self.mcp.missing_endpoint = False
        missing = self.adapter.pull({}, history.cursor)
        self.assertEqual(
            {row["source_id"] for row in missing.changes if row["deleted"]},
            {
                "tasks/t1",
                "projects/p1",
            },
        )
        self.write(
            [export_task("t1", "Stale task copy")],
            [export_project("p1", "Stale project copy")],
        )
        self.select()
        replay = self.adapter.replay_cursor(missing.cursor)
        reread = self.adapter.pull_offline(replay)
        self.assertEqual(reread.changes, [])
        self.assertEqual(
            reread.cursor["state"]["dragon_deleted"], ["projects/p1", "tasks/t1"]
        )

    def test_partial_and_older_snapshots_do_not_remove_or_regress_records(self):
        self.write(
            [
                export_task("t1", "Keep newest", updatedAt="2026-07-12T10:00:00Z"),
                export_task("t2", "Keep omitted"),
            ]
        )
        self.select()
        first = self.adapter.pull_offline({})
        self.write(
            [export_task("t1", "Old backup", updatedAt="2026-04-01T16:00:00.000Z")]
        )
        self.select()
        second = self.adapter.pull_offline(first.cursor)
        self.assertEqual(second.changes, [])
        self.assertEqual(set(second.cursor["inventory"]), {"tasks/t1", "tasks/t2"})

    def test_programmed_workspace_sync_respects_policy_and_never_calls_mcp_offline(
        self,
    ):
        directory = self.folder / "desk"
        directory.mkdir()
        desk = Desk(directory, mode="workspace")
        desk.connections._keychain = self.keychain
        desk.connections.http = self.mcp
        desk.connections.configure("dragon", {"token": "offline-control"})
        self.write([export_task("t01", "Historically approved rollout")])
        with desk.tx(write=True) as db:
            names = desk.vault.policy(db)["enabled_sources"]
            desk.vault.configure_policy(
                db, [name for name in names if name != SOURCE], None
            )
        options = {"export_path": str(self.export), "export_confirmation": True}
        with patch("dragon_workspace_export.read_workspace_export") as reader:
            with self.assertRaisesRegex(ValueError, "Enable Taming the Dragon"):
                desk.action(
                    "configure_connection", {"source": "dragon", "options": options}
                )
            reader.assert_not_called()
        with desk.tx(write=True) as db:
            desk.vault.configure_policy(db, names, None)
        desk.action("configure_connection", {"source": "dragon", "options": options})
        desk.sync_workspace(False)
        self.assertFalse(self.mcp.calls)
        with desk.tx() as db:
            [row] = desk.vault.evidence(db)
            self.assertEqual(row["title"], "Historically approved rollout")
            self.assertEqual(row["source"], SOURCE)
            self.assertEqual(row["source_id"], "tasks/t01")
        desk.sync_workspace(True)
        with desk.tx(write=True) as db:
            self.assertEqual(desk.vault.evidence(db), [])
            desk.vault.configure_policy(db, names, 1)
            desk.vault.configure_policy(db, names, None)
        self.write([export_task("t01", "Historical copy of a confirmed deletion")])
        desk.action("configure_connection", {"source": "dragon", "options": options})
        desk.sync_workspace(False)
        with desk.tx() as db:
            self.assertEqual(desk.vault.evidence(db), [])

    def test_local_folders_reserve_dragon_exports_for_structured_ingest(self):
        self.write([export_task("t01", "Historic backup")])
        self.select()
        automatic = self.folder / "dragon-tasks-and-projects-2026-12-03.json"
        automatic.write_bytes(self.export.read_bytes())
        (self.folder / "brief.txt").write_text("Respond to Morgan.")
        self.cloud.configure("Local folders", {"paths": [str(self.folder)]})
        results = self.cloud.adapters()["Local folders"].pull({}, {})
        self.assertEqual(
            [row["body"] for row in results.changes], ["Respond to Morgan."]
        )

    def test_export_symlink_and_other_collections_are_rejected(self):
        self.write([export_task("t01", "Historic backup")])
        link = self.folder / "alias.json"
        link.symlink_to(self.export)
        with self.assertRaisesRegex(DragonExportError, "could not open"):
            read_workspace_export(str(link))
        self.export.write_text(json.dumps({"tasks": [], "settings": {}}))
        with self.assertRaisesRegex(DragonExportError, "containing tasks and projects"):
            read_workspace_export(str(self.export))


if __name__ == "__main__":
    unittest.main()
