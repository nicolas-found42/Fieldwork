"""Regression checks use the shipped Jev responses and a temporary, network-denied vault."""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desk import Desk
from judgments import MODEL, NeedsJudgment, replay, validate
from scenarios import REQUESTS


class Flight(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        guard = patch.object(
            socket.socket, "connect", side_effect=AssertionError("Outbound socket")
        )
        guard.start()
        self.addCleanup(guard.stop)
        self.desk = Desk(self.root)
        self.desk.action("session", {})

    def submit(self, account="fenwick", prompt=None):
        self.desk.action(
            "request", {"account": account, "prompt": prompt or next(iter(REQUESTS))}
        )

    def drain(self):
        for _ in range(150):
            if not self.desk.tick():
                return self.desk.state()["jobs"]
        self.fail("Worker did not settle")

    def act(self, action, job, **options):
        return self.desk.action(
            action, {"id": job["id"], "revision": job["revision"], **options}
        )

    def test_offline_reconnect_stale_regenerate_approval_and_retry(self):
        self.submit()
        j = self.drain()[0]
        self.assertEqual(j["stage"], "ready")
        self.assertEqual(
            [r["id"] for r in j["pack"]],
            ["fenwick-call", "fenwick-deal", "fenwick-mail"],
        )
        with self.assertRaises(ValueError):
            self.act("approve", j, acknowledged=True)
        self.desk.action("simulate", {"account": "fenwick"})
        self.assertFalse(self.desk.state()["jobs"][0]["changes"])
        synced = self.desk.action("connection", {})
        self.assertEqual(
            [r["id"] for r in synced["jobs"][0]["changes"]],
            ["fenwick-call", "fenwick-mail"],
        )
        self.assertEqual(synced["outbox"], [])
        with self.assertRaises(ValueError):
            self.act("approve", j, acknowledged=True)
        self.act("regenerate", j)
        updated = self.drain()[0]
        self.assertIn("day shift", updated["body"])
        with self.assertRaises(ValueError):
            self.act("approve", j, acknowledged=True)
        result = self.act("approve", updated, acknowledged=True)
        self.assertEqual(
            {o["destination"] for o in result["outbox"]},
            {"Gmail drafts", "Taming the Dragon"},
        )
        self.assertEqual(len(self.act("approve", updated)["outbox"]), 2)
        for item in result["outbox"]:
            self.assertEqual(json.loads(item["payload"])["body"], updated["body"])

    def test_restores_legacy_session_account_and_keeps_new_selection(self):
        self.submit()
        self.desk = Desk(self.root)
        state = self.desk.state()
        self.assertEqual(state["session_account"], "fenwick")
        session = state["session"]
        other = next(key for key in state["accounts"] if key != "fenwick")
        state = self.desk.action(
            "select_session_account", {"session": session, "account": other}
        )
        self.assertEqual(state["session"], session)
        self.assertEqual(state["notes"][0]["account"], "fenwick")
        self.assertEqual(Desk(self.root).state()["session_account"], other)
        with self.assertRaisesRegex(ValueError, "session has changed"):
            self.desk.action(
                "select_session_account", {"session": "old", "account": "fenwick"}
            )
        self.assertEqual(self.desk.state()["session_account"], other)
        self.desk.action("session", {"active": False})
        self.assertIsNone(self.desk.state()["session_account"])

    def test_sessions_resume_and_multi_output(self):
        self.submit(prompt=list(REQUESTS)[2])
        self.desk.tick()
        self.desk.tick()
        old = self.desk.state()["jobs"][-1]
        self.desk = Desk(self.root)
        new = self.desk.state()["jobs"][-1]
        self.assertEqual((new["stage"], new["trace"]), (old["stage"], old["trace"]))
        jobs = self.drain()
        self.assertEqual({j["kind"] for j in jobs}, {"email", "brief"})
        self.assertEqual([j["stage"] for j in jobs], ["ready", "ready"])
        self.assertEqual(len(list((self.root / "vault/outputs").glob("*.md"))), 2)
        self.assertEqual(len(list((self.root / "vault/sessions").glob("*.md"))), 1)

    def test_edit_snooze_wake_uncertainty(self):
        self.submit()
        j = self.drain()[0]
        unchanged = self.act("edit", j, body=j["body"])["jobs"][0]
        self.assertEqual(unchanged["trace"], j["trace"])
        self.assertEqual(unchanged["revision"], j["revision"])
        j = self.act("snooze", j)["jobs"][0]
        self.assertEqual(j["stage"], "snoozed")
        unchanged = self.act("edit", j, body=j["body"])["jobs"][0]
        self.assertEqual(unchanged["stage"], "snoozed")
        self.assertEqual(unchanged["revision"], j["revision"])
        j = self.act("wake", j)["jobs"][0]
        j = self.act("edit", j, body=j["body"] + "\nWe guarantee a $99,000 rebate.")[
            "jobs"
        ][0]
        self.assertEqual(j["stage"], "blocked")
        self.assertIn("No recorded Jev", j["issue"])
        self.desk.action("connection", {})
        with self.assertRaises(ValueError):
            self.act("approve", j, acknowledged=True)
        self.assertEqual(self.act("reject", j)["jobs"][0]["stage"], "rejected")

    def test_outside_markdown_edits_win(self):
        self.submit()
        j = self.drain()[0]
        output = self.root / "vault/outputs" / (j["id"] + ".md")
        output.write_text(output.read_text() + "\nHuman note.\n")
        self.desk.action("connection", {})
        with self.assertRaises(ValueError):
            self.act("approve", j, acknowledged=True)
        j = self.act("edit", j, from_file=True)["jobs"][0]
        self.assertIn("Human note.", j["body"])
        self.assertEqual(j["stage"], "blocked")
        note = self.root / "vault/email/fenwick-mail.md"
        original = note.read_text() + "\nPrivate annotation.\n"
        note.write_text(original)
        self.desk.action("simulate", {"account": "fenwick"})
        self.assertEqual(note.read_text(), original)
        self.assertTrue(
            (self.root / "vault/_system/source-copies/email/fenwick-mail.md").is_file()
        )
        self.act("regenerate", j)
        self.assertEqual(self.drain()[0]["stage"], "blocked")

    def test_bulk_rolls_back_and_retries(self):
        for _ in range(2):
            self.submit(prompt=list(REQUESTS)[1])
        jobs = self.drain()
        self.desk.action("connection", {})
        ids = [j["id"] for j in jobs]
        revisions = {j["id"]: j["revision"] for j in jobs}
        with self.assertRaises(ValueError):
            self.desk.action(
                "bulk", {"ids": ids, "revisions": {ids[0]: revisions[ids[0]]}}
            )
        self.assertEqual(self.desk.state()["outbox"], [])
        self.assertEqual(
            len(
                self.desk.action("bulk", {"ids": ids, "revisions": revisions})["outbox"]
            ),
            4,
        )

    def test_unseen_request_and_low_probability_do_not_release(self):
        self.submit(prompt="Create a new enterprise agreement.")
        self.assertFalse(self.drain())
        self.assertIn("Unrecorded", self.desk.state()["events"][0]["detail"])
        self.submit(account="larkspur")
        j = self.drain()[0]
        self.assertEqual(j["stage"], "blocked")
        self.assertIn("invented_owner", j["issue"])
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_model_and_answer_validation(self):
        record = next(iter(replay().entries.values()))
        for bad in (
            {"model": "unexpected", "answers": {}},
            {"model": MODEL, "answers": {}},
        ):
            with self.assertRaises(NeedsJudgment):
                validate(record["request"], bad)


if __name__ == "__main__":
    unittest.main()
