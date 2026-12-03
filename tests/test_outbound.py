import base64
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from email import message_from_bytes, policy
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from outbound import Outbox
from outbound_adapters import DeliveryError, ProviderHTTPError

APPROVED_AT = "2026-12-03T19:00:00+00:00"


class Connections:
    def __init__(self):
        self.settings = {
            key: {"connection_id": f"one-{key}"}
            for key in ("gmail", "drive", "hubspot", "asana", "notion", "dragon")
        }
        self.settings["notion"]["page_id"] = "notion-page"
        self.settings["asana"]["project_id"] = "110"
        self.settings["hubspot"]["portal_id"] = "202"
        self.permissions = []
        self.denied = set()

    def options(self, provider):
        return dict(self.settings[provider])

    def token(self, provider, permission):
        self.permissions.append((provider, permission))
        if (provider, permission) in self.denied:
            raise ValueError("private credential metadata")
        return "synthetic-token"


def payload(kind, operation, **values):
    return {
        "body": "## Decisions\n\nShare the rollout plan. [[fixture-2]]",
        "mode": "live",
        "title": "Acme rollout",
        "kind": kind,
        "operation": operation,
        "source_ids": ["fixture-2"],
        **values,
    }


class OutboundTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.connections = Connections()
        self.transport = Mock()
        self.path = Path(self.directory.name) / "desk.sqlite3"
        self.outbox = Outbox(self.path, self.connections, self.transport)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "create table outbox(job text,destination text,stamp text,payload text,primary key(job,destination))"
            )
            self.outbox.prepare(db)

    def approve(self, job, destination, value):
        with self.outbox.tx() as db:
            db.execute(
                "insert into outbox values(?,?,?,?)",
                (
                    job,
                    destination,
                    APPROVED_AT,
                    json.dumps(self.outbox.bind(destination, value)),
                ),
            )

    def rows(self):
        with self.outbox.tx() as db:
            return {
                (row["job"], row["destination"]): row for row in self.outbox.rows(db)
            }

    def test_draft_scope_mime_receipt_and_simulated_compatibility(self):
        envelope = {
            "to": "buyer@example.com",
            "cc": ["buyer2@example.com"],
            "subject": "Rollout café",
            "body": "Hello Buyer.\n\nThanks,\nTeam",
        }
        self.approve(
            "real", "Gmail drafts", payload("email", "create_draft", **envelope)
        )
        self.approve(
            "demo",
            "Gmail drafts",
            payload("email", "create_draft", mode="simulated", **envelope),
        )
        self.transport.return_value = {
            "id": "draft-100",
            "message": {"id": "message-100"},
        }
        self.assertEqual(self.outbox.drain(online=lambda: False), 0)
        self.transport.assert_not_called()
        self.assertEqual(self.outbox.drain(), 1)
        self.assertEqual(self.outbox.drain(), 0)
        self.assertEqual(self.connections.permissions, [("gmail", "draft")])
        (method, endpoint, _), options = self.transport.call_args
        self.assertEqual(
            (method, endpoint),
            ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts"),
        )
        raw = base64.urlsafe_b64decode(options["body"]["message"]["raw"])
        message = message_from_bytes(raw, policy=policy.default)
        self.assertEqual(str(message["Subject"]), "Rollout café")
        self.assertEqual(str(message["To"]), "buyer@example.com")
        self.assertEqual(str(message["Cc"]), "buyer2@example.com")
        self.assertEqual(
            message.get_content().splitlines(), envelope["body"].splitlines()
        )
        rows = self.rows()
        self.assertEqual(rows["demo", "Gmail drafts"]["status"], "simulated")
        self.assertEqual(rows["real", "Gmail drafts"]["receipts"][0]["id"], "draft-100")
        self.assertNotIn("_delivery_binding", rows["real", "Gmail drafts"]["payload"])

    def test_send_permission_is_separate_and_account_is_bound(self):
        self.approve(
            "job",
            "Gmail sent",
            payload(
                "email", "send_email", to="buyer@example.com", cc=[], subject="Rollout"
            ),
        )
        self.connections.denied.add(("gmail", "send"))
        self.outbox.drain()
        row = self.rows()["job", "Gmail sent"]
        self.assertEqual(row["status"], "awaiting_connection")
        self.assertNotIn("private", row["detail"])
        self.transport.assert_not_called()
        self.connections.denied.clear()
        self.connections.settings["gmail"]["connection_id"] = "a-different-user"
        with self.outbox.tx() as db:
            self.outbox.retry(db, "job", "Gmail sent")
        self.outbox.drain()
        self.transport.assert_not_called()
        self.assertEqual(self.rows()["job", "Gmail sent"]["status"], "failed")
        self.connections.settings["gmail"]["connection_id"] = "one-gmail"
        with self.outbox.tx() as db:
            self.outbox.retry(db, "job", "Gmail sent")
        self.transport.return_value = {"id": "sent-receipt"}
        self.outbox.drain()
        self.assertTrue(self.transport.call_args.args[1].endswith("/messages/send"))
        self.assertEqual(set(self.transport.call_args.kwargs["body"]), {"raw"})
        self.assertTrue(
            all(pair == ("gmail", "send") for pair in self.connections.permissions)
        )

    def test_drive_native_uploads_and_dragon_link_after_primary_receipt(self):
        brief = payload("brief", "create_document", format="docx")
        slides = payload(
            "deck",
            "create_presentation",
            format="pptx",
            slides=[
                {"title": "Plan", "bullets": ["A rollout"], "notes": "Speaker notes"}
            ],
        )
        task = {
            "title": "Share the rollout plan",
            "due": "2026-12-04",
            "owner": "self",
            "source_ids": ["fixture-2"],
        }
        self.connections.settings["drive"]["folder_id"] = "approved-folder"
        # Database insertion order must not make the companion publish first.
        self.approve(
            "doc",
            "Taming the Dragon",
            {**brief, "operation": "add_to_work_plan", "tasks": [task]},
        )
        self.approve("ppt", "Google Slides", slides)
        self.approve("doc", "Drive documents", brief)
        self.transport.side_effect = [
            {"id": "slides-file"},
            {"id": "doc-file"},
            {"result": {"content": [{"type": "text", "text": '{"id":"t-approved"}'}]}},
            {
                "result": {
                    "content": [{"type": "text", "text": '{"id":"t-commitment"}'}]
                }
            },
        ]
        self.outbox.drain()
        calls = self.transport.call_args_list
        self.assertEqual(len(calls), 4)
        for call, native, blob in zip(
            calls[:2], ("presentation", "document"), (b"ppt/", b"word/"), strict=True
        ):
            data = call.kwargs["body"]
            self.assertIn(f"application/vnd.google-apps.{native}".encode(), data)
            self.assertIn(b"approved-folder", data)
            self.assertIn(blob, data)
            self.assertIn(b"fieldworkDelivery", data)
        companion = calls[2].kwargs["body"]["params"]["arguments"]
        self.assertEqual(
            companion["artifactRef"]["url"],
            "https://docs.google.com/document/d/doc-file/edit",
        )
        self.assertEqual(companion["status"], "done")
        self.assertEqual(
            calls[3].kwargs["body"]["params"]["arguments"]["due"], "2026-12-04"
        )
        self.assertEqual(len(self.rows()["doc", "Taming the Dragon"]["receipts"]), 2)

    def test_drive_presentation_keeps_the_approved_powerpoint(self):
        self.approve(
            "ppt",
            "Drive presentations",
            payload(
                "deck",
                "create_presentation",
                format="pptx",
                slides=[
                    {
                        "title": "Plan",
                        "bullets": ["A rollout"],
                        "notes": "Working notes",
                    }
                ],
            ),
        )
        self.transport.return_value = {"id": "raw-file"}
        self.outbox.drain()
        body = self.transport.call_args.kwargs["body"]
        self.assertIn(b'"name": "Acme rollout.pptx"', body)
        self.assertNotIn(b"application/vnd.google-apps.presentation", body)
        self.assertEqual(
            self.rows()["ppt", "Drive presentations"]["receipts"][0]["url"],
            "https://drive.google.com/file/d/raw-file/view",
        )

    def test_waiting_row_can_use_first_sign_in_but_preserves_approved_target(self):
        self.connections.settings["notion"].update(status="setup required")
        self.connections.denied.add(("notion", "write"))
        self.approve("n", "Notion", payload("messaging", "create_page", format="md"))
        self.outbox.drain()
        self.assertEqual(self.rows()["n", "Notion"]["status"], "awaiting_connection")
        self.transport.assert_not_called()
        self.connections.settings["notion"].update(
            status="connected", connection_id="signed-in"
        )
        self.connections.denied.clear()
        with self.outbox.tx() as db:
            self.outbox.retry(db, "n", "Notion")
        self.transport.return_value = {"id": "notion-receipt"}
        self.outbox.drain()
        self.assertEqual(self.rows()["n", "Notion"]["status"], "delivered")
        self.assertEqual(
            self.transport.call_args.kwargs["body"]["parent"]["page_id"], "notion-page"
        )

    def test_restart_recovers_drive_receipt_without_resending(self):
        self.approve(
            "job", "Drive documents", payload("brief", "create_document", format="docx")
        )
        self.transport.side_effect = DeliveryError(
            "Timeout after request.", "uncertain"
        )
        self.outbox.drain()
        self.assertEqual(self.rows()["job", "Drive documents"]["status"], "uncertain")
        with self.outbox.tx() as db:
            self.outbox.retry(db, "job", "Drive documents")
        self.transport.reset_mock(side_effect=True)
        self.transport.return_value = {"files": [{"id": "found-drive"}]}
        restarted = Outbox(self.path, self.connections, self.transport)
        restarted.drain()
        (method, uri, _), args = self.transport.call_args
        self.assertEqual(method, "GET")
        self.assertIn("fieldworkDelivery", parse_qs(urlsplit(uri).query)["q"][0])
        self.assertFalse(args)
        self.assertEqual(self.rows()["job", "Drive documents"]["status"], "delivered")

    def test_crash_during_send_requires_receipt_without_resending(self):
        self.approve(
            "email",
            "Gmail sent",
            payload("email", "send_email", to="buyer@example.com", subject="Rollout"),
        )
        self.transport.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.outbox.drain()
        self.assertEqual(self.rows()["email", "Gmail sent"]["status"], "delivering")
        self.transport.reset_mock(side_effect=True)
        Outbox(self.path, self.connections, self.transport).drain()
        self.transport.assert_not_called()
        self.assertEqual(self.rows()["email", "Gmail sent"]["status"], "uncertain")
        with self.outbox.tx() as db:
            with self.assertRaises(ValueError):
                self.outbox.retry(db, "email", "Gmail sent")
            self.outbox.resolve(db, "email", "Gmail sent", "verified-remote-message")
        self.outbox.drain()
        self.transport.assert_not_called()
        self.assertEqual(
            self.rows()["email", "Gmail sent"]["receipts"][0]["confirmed_by"],
            "reviewer",
        )

    def test_hubspot_association_and_task_resume_after_explicit_refusal(self):
        tasks = [
            {"title": "Send pricing", "due": "2026-12-04"},
            {"title": "Call the partner", "due": "Friday"},
        ]
        self.approve(
            "note",
            "HubSpot notes",
            payload("crm_note", "create_note", deal="Acme rollout"),
        )
        self.approve(
            "tasks",
            "HubSpot tasks",
            payload("task", "create_tasks", hubspot_deal_id="401", tasks=tasks),
        )
        self.transport.side_effect = [
            {
                "total": 1,
                "results": [{"id": "401", "properties": {"dealname": "Acme rollout"}}],
            },
            {"id": "701"},
            {"id": "702"},
            ProviderHTTPError(429, write=True),
        ]
        self.outbox.drain()
        calls = self.transport.call_args_list
        note = calls[1].kwargs["body"]
        self.assertEqual(
            note["associations"][0],
            {
                "to": {"id": "401"},
                "types": [
                    {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 214}
                ],
            },
        )
        self.assertNotIn("[[", note["properties"]["hs_note_body"])
        first = calls[2].kwargs["body"]["properties"]
        self.assertEqual(first["hs_task_subject"], "Send pricing")
        self.assertEqual(first["hs_timestamp"], "2026-12-04T17:00:00+00:00")
        self.assertEqual(self.rows()["tasks", "HubSpot tasks"]["status"], "failed")
        with self.outbox.tx() as db:
            self.outbox.retry(db, "tasks", "HubSpot tasks")
        self.transport.reset_mock(side_effect=True)
        self.transport.return_value = {"id": "703"}
        self.outbox.drain()
        self.assertEqual(self.transport.call_count, 1)
        second = self.transport.call_args.kwargs["body"]["properties"]
        self.assertEqual(second["hs_task_subject"], "Call the partner")
        self.assertIn("Due wording: Friday", second["hs_task_body"])
        self.assertEqual(
            [r["id"] for r in self.rows()["tasks", "HubSpot tasks"]["receipts"]],
            ["702", "703"],
        )

    def test_notion_and_asana_target_the_configured_destinations(self):
        self.approve("n", "Notion", payload("messaging", "create_page", format="md"))
        task = {"title": "Send pricing", "due": "2026-12-04", "owner": "self"}
        self.approve("a", "Asana tasks", payload("task", "create_tasks", tasks=[task]))
        self.transport.side_effect = [
            {"id": "notion-receipt", "url": "https://www.notion.so/page"},
            {
                "data": {
                    "gid": "4040",
                    "permalink_url": "https://app.asana.com/0/110/4040",
                }
            },
        ]
        self.outbox.drain()
        note, asana = self.transport.call_args_list
        self.assertEqual(
            note.kwargs["body"]["parent"], {"type": "page_id", "page_id": "notion-page"}
        )
        self.assertIn("Share the rollout plan.", note.kwargs["body"]["markdown"])
        self.assertEqual(asana.kwargs["body"]["data"]["projects"], ["110"])
        self.assertEqual(asana.kwargs["body"]["data"]["due_on"], "2026-12-04")
        self.assertEqual(self.rows()["n", "Notion"]["status"], "delivered")
        self.assertEqual(self.rows()["a", "Asana tasks"]["status"], "delivered")


if __name__ == "__main__":
    unittest.main()
