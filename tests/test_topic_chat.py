import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_journal import DAY, STAMP, load, records

from desk import Desk

PRIVATE = "The handoff note mentions a private cedar archive."


def fixtures():
    notes = records()
    notes["Slack"] = [
        {
            "source_id": "slack",
            "title": "Handoff discussion",
            "body": "The handoff is blocked on sign-off.",
            "folder": "docs",
            "modified_at": STAMP,
        }
    ]
    notes["Google Calendar"][0]["title"] = "Handoff review"
    notes["Google Drive"][0]["title"] = "Handoff plan"
    return notes


class TopicChatTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.desk = Desk(self.root, mode="workspace")
        self.groups = fixtures()
        self.ids = load(self.desk, self.groups)
        self.thread = self.start(
            "Handoff topic", ["review", "slack", "event-1", "limited"]
        )

    def start(self, title, selected):
        return self.desk.chat_action(
            {
                "action": "save_topic_chat",
                "data": {
                    "title": title,
                    "sources": [self.ids[key] for key in selected],
                },
            }
        )["id"]

    def current(self):
        return self.desk.chat_records(self.thread)

    def act(self, action, **args):
        return self.desk.chat_action(
            {
                "action": action,
                "id": self.thread,
                "revision": self.current()["revision"],
                **args,
            }
        )

    def prompt(self, message="What is the handoff status?", **args):
        return self.act("send_topic_chat", message=message, **args)

    def private_entry(self):
        return self.desk.journal_action(
            {
                "action": "save_journal",
                "data": {
                    "title": "Handoff reflection",
                    "period": "day",
                    "start": DAY,
                    "zone": "UTC",
                    "prose": PRIVATE,
                },
            }
        )["id"]

    def share(self, identity, allowed):
        self.desk.journal_action(
            {
                "action": "share_journal",
                "id": identity,
                "revision": self.desk.journal_records(identity)["revision"],
                "allowed": allowed,
            }
        )

    def select(self, sources):
        self.act(
            "save_topic_chat",
            data={"title": self.current()["title"], "sources": sources},
        )

    def test_conflicting_sources_keep_quotes_and_evidence_limits(self):
        self.prompt()
        view = self.current()
        [turn] = view["turns"]
        records_in_turn = {row["source"]: row for row in turn["observations"]}
        self.assertTrue(turn["status_conflict"])
        self.assertIn(
            "Status: Complete", records_in_turn[self.ids["review"]]["passages"]
        )
        self.assertIn(
            "The handoff is blocked on sign-off.",
            records_in_turn[self.ids["slack"]]["passages"],
        )
        self.assertEqual(
            records_in_turn[self.ids["event-1"]]["kind"], "Scheduled event"
        )
        self.assertNotIn(self.ids["limited"], records_in_turn)
        source = next(row for row in turn["packet"] if row["id"] == self.ids["limited"])
        self.assertFalse(source["content_available"])
        self.assertTrue(source["captured"])
        self.prompt("Was astronomy discussed?")
        self.assertEqual(self.current()["turns"][-1]["observations"], [])
        self.assertFalse(self.desk.state()["online"])
        self.assertEqual(self.desk.state()["accounts"], {})

    def test_refresh_and_pins_preserve_original_answer_across_reopen(self):
        self.act("pin_topic_chat", data={"body": "I think the handoff owner changed."})
        self.prompt()
        pin = self.current()["pins"][0]["id"]
        self.act(
            "pin_topic_chat",
            data={"pin": pin, "body": "I think two handoff owners changed."},
        )
        self.groups["Asana"][0]["body"] = "Status: Blocked\nDue: 2026-12-05"
        load(self.desk, self.groups)
        old = self.current()
        self.assertEqual(old["packet"][0]["availability"], "updated")
        self.prompt()
        self.act("refresh_topic_chat")
        self.assertTrue(self.current()["changes"])
        self.prompt()
        self.act("remove_topic_chat_pin", data={"pin": pin})
        self.desk = Desk(self.root, mode="workspace")
        load(self.desk, self.groups)
        current = self.current()
        first, second, third = current["turns"]
        self.assertEqual(first["packet_version"], second["packet_version"])
        self.assertGreater(third["packet_version"], first["packet_version"])
        self.assertIn("Status: Complete", first["observations"][0]["passages"])
        self.assertIn("Status: Blocked", third["observations"][0]["passages"])
        self.assertEqual(first["pins"][0]["body"], "I think the handoff owner changed.")
        self.assertEqual(
            second["pins"][0]["body"], "I think two handoff owners changed."
        )
        self.assertEqual(current["pins"], [])
        other = self.start("Another topic", [])
        self.assertEqual(self.desk.chat_records(other)["pins"], [])

    def test_journal_grant_requires_selection_and_revoke_redacts_prior_evidence(self):
        journal_id = self.private_entry()
        key = "journal-" + journal_id
        self.assertNotIn(key, {row["id"] for row in self.current()["choices"]})
        self.share(journal_id, True)
        self.assertIn(key, {row["id"] for row in self.current()["choices"]})
        self.prompt()
        self.assertNotIn(
            key, {row["id"] for row in self.current()["turns"][-1]["packet"]}
        )
        self.select([key])
        with patch(
            "desk.generate",
            return_value="Possible interpretation: private cedar archive.",
        ) as writer:
            self.prompt(local_suggestions=True)
        self.assertIn("private cedar archive", writer.call_args.args[0]["prompt"])
        self.select([])
        with patch("desk.generate", return_value="Explore other sources.") as writer:
            self.prompt(local_suggestions=True)
        self.assertNotIn("private cedar archive", writer.call_args.args[0]["prompt"])
        self.assertIn(
            "private cedar archive", str(self.current()["turns"][1]["observations"])
        )
        self.share(journal_id, False)
        self.act("review_topic_chat")
        saved = self.current()
        old = saved["turns"][1]
        self.assertEqual(old["packet"][0]["availability"], "unavailable")
        self.assertEqual(old["observations"], [])
        self.assertEqual(old["suggestion"], "")
        output = self.desk.chat_export(self.thread, saved["revision"]).decode()
        self.assertNotIn("private cedar archive", output)
        self.assertIn("original passages are unavailable", output)
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_journal_revocation_during_local_answer_rejects_stale_packet(self):
        identity = self.private_entry()
        self.share(identity, True)
        self.select(["journal-" + identity])

        def withdraw(*args, **kwargs):
            self.share(identity, False)
            return "A suggestion from the old reflection."

        with (
            patch("desk.generate", side_effect=withdraw),
            self.assertRaisesRegex(ValueError, "Evidence access changed"),
        ):
            self.prompt(local_suggestions=True)
        self.assertEqual(self.current()["turns"], [])
        self.assertEqual(self.current()["packet"][0]["availability"], "unavailable")
