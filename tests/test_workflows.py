"""Exercise the desk's offline-first workflow through its public actions."""

import json
import socket
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from desk import Desk
from vault import frontmatter


class Workflows(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        denied = patch.object(
            socket.socket, "connect", side_effect=AssertionError("External connection")
        )
        denied.start()
        self.addCleanup(denied.stop)
        self.desk = Desk(self.root)
        self.session_id = self.desk.action("session", {"active": True})["session"]

    def request(self, prompt, **args):
        return self.desk.action(
            "request", {"account": "fenwick", "prompt": prompt, **args}
        )

    def review(self, action, job, **args):
        return self.desk.action(
            action, {"id": job["id"], "revision": job["revision"], **args}
        )

    def drain(self):
        for _ in range(100):
            if not self.desk.tick():
                return self.desk.state()["jobs"]
        self.fail("The offline worker did not finish.")

    def test_flight_request_resumes_and_session_commands_do_not_stale_drafts(self):
        self.assertEqual(
            self.desk.action("session", {"active": True})["session"], self.session_id
        )
        self.request(
            "Decision: Retain the paper checklist title for the supervisor trial.",
            input="voice",
        )
        self.desk.action("session", {"active": False})
        self.assertIsNone(self.desk.action("session", {"active": False})["session"])
        self.desk.action("session", {"active": True})
        answer = self.request("What do I know about the supervisor trial?")["response"]
        self.assertEqual(answer["kind"], "research")
        self.assertTrue(
            any(source.get("note_kind") == "decision" for source in answer["sources"])
        )
        latest = self.request(
            "Draft the follow-up to the customer from Tuesday’s call, and a one-page "
            "brief for the partner meeting."
        )
        self.assertEqual(
            {job["kind"] for job in latest["jobs"]}, {"email", "partner_brief"}
        )
        for _ in range(4):
            self.desk.tick()
        checkpoint = self.desk.state()["jobs"]
        self.desk = Desk(self.root)
        self.assertEqual(
            [job["stage"] for job in self.desk.state()["jobs"]],
            [job["stage"] for job in checkpoint],
        )
        jobs = self.drain()
        self.assertEqual({job["stage"] for job in jobs}, {"ready"})
        for job in jobs:
            self.assertTrue(job["pack"])
            self.assertFalse(any(row.get("folder") == "outputs" for row in job["pack"]))
            self.assertFalse(
                any(
                    row.get("folder") == "sessions"
                    and row.get("note_kind") != "decision"
                    for row in job["pack"]
                )
            )
        answer = self.request("What's in the queue?", input="voice")["response"]
        self.assertEqual(answer["text"], "2 items in review. 0 jobs in progress.")
        shown = self.request("Show me the brief", input="voice")["response"]
        self.assertEqual(
            shown["job_id"], next(j["id"] for j in jobs if j["kind"] == "partner_brief")
        )
        self.assertFalse(any(job["changes"] for job in self.desk.state()["jobs"]))
        self.assertTrue(
            any(note["input"] == "voice" for note in self.desk.state()["notes"])
        )
        decisions = [f.read_text() for f in (self.root / "vault/sessions").glob("*.md")]
        self.assertTrue(
            any(
                'note_kind: "decision"' in entry and "supervisor trial" in entry
                for entry in decisions
            )
        )

    def test_edit_learning_reconnect_approval_and_send_preference(self):
        self.request("Write a follow-up email after the checklist discussion.")
        email = self.drain()[0]
        self.assertEqual(email["destination"], "Gmail drafts")
        edited = self.review(
            "edit", email, body=email["body"].replace("Hi Jules,", "Hello Jules,")
        )["jobs"][0]
        self.assertEqual(edited["stage"], "ready")
        with self.assertRaisesRegex(ValueError, "Reconnect"):
            self.review("approve", edited, acknowledged=True)
        self.assertFalse(self.desk.state()["outbox"])
        self.desk.action("connection", {"online": True})
        approved = self.review("approve", edited, acknowledged=True)
        self.assertEqual(
            {row["destination"] for row in approved["outbox"]},
            {"Gmail drafts", "Taming the Dragon"},
        )
        self.assertEqual(approved["edits"][0]["after"], edited["body"])
        self.request(
            "Write another follow-up email about the inventory handoff.",
            priority="high",
        )
        second = self.drain()[0]
        self.assertTrue(second["body"].startswith("Hello Jules,"))
        self.assertEqual(second["priority"], "high")
        self.desk.action("settings", {"send_on_approve": True})
        with self.assertRaisesRegex(ValueError, "draft changed"):
            self.review("approve", second, acknowledged=True)
        latest = self.desk.state()["jobs"]
        self.assertEqual(latest[0]["destination"], "Gmail sent")
        self.assertEqual(latest[1]["destination"], "Gmail drafts")
        sent = self.review("approve", latest[0], acknowledged=True)
        copies = [row for row in sent["outbox"] if row["job"] == second["id"]]
        self.assertEqual(
            {row["destination"] for row in copies}, {"Gmail sent", "Taming the Dragon"}
        )
        bodies = {r["destination"]: json.loads(r["payload"])["body"] for r in copies}
        self.assertEqual(bodies["Taming the Dragon"], second["body"])
        self.assertNotIn("[[", bodies["Gmail sent"])
        self.assertTrue(bodies["Gmail sent"].startswith("Hello Jules,"))

    def test_source_change_regeneration_snooze_and_mixed_type_bulk(self):
        self.request("Prepare an internal account brief.")
        self.request("Draft a partner brief about the inventory handoff review.")
        before = self.drain()
        self.assertEqual({job["destination"] for job in before}, {"Drive documents"})
        self.desk.action(
            "simulate", {"account": "fenwick", "source": "Google Calendar"}
        )
        self.assertFalse(any(j["changes"] for j in self.desk.state()["jobs"]))
        connected = self.desk.action("connection", {"online": True})
        partner = next(j for j in connected["jobs"] if j["kind"] == "partner_brief")
        calendar = next(c for c in partner["changes"] if c["id"] == "fenwick-calendar")
        self.assertEqual(
            (calendar["reason"], calendar["source"]), ("changed", "Google Calendar")
        )
        self.assertNotEqual(calendar["before"], calendar["after"])
        guidance = "Keep the notes concise and lead with the handoff discussion."
        updated = self.review(
            "regenerate", partner, instruction=guidance, revision_mode="concise"
        )
        self.assertEqual(updated["jobs"][0]["instruction"], guidance)
        partner = self.drain()[0]
        self.assertEqual(partner["stage"], "ready")
        self.assertFalse(partner["changes"])
        self.assertIn(guidance, json.dumps(partner["trace"]))
        now = datetime.now(UTC)
        snoozed = self.review(
            "snooze", partner, until=(now + timedelta(minutes=15)).isoformat()
        )
        self.assertEqual(snoozed["jobs"][0]["stage"], "snoozed")
        with patch("desk.datetime", wraps=datetime) as clock:
            clock.now.return_value = now + timedelta(hours=1)
            self.desk.tick()
        jobs = self.desk.state()["jobs"]
        self.assertEqual(jobs[0]["stage"], "ready")
        ids = [j["id"] for j in jobs]
        result = self.desk.action(
            "bulk",
            {
                "ids": ids,
                "revisions": {j["id"]: j["revision"] for j in jobs},
                "acknowledged": ids,
            },
        )
        self.assertTrue(all(j["stage"] == "approved" for j in result["jobs"]))
        self.assertEqual(len(result["outbox"]), 4)

    def test_link_only_change_reports_metadata_without_changing_note_text(self):
        source = self.root / "vault" / "docs" / "Supervisor checklist.md"
        body = "Discuss the handoff checklist with the shift supervisor."

        def save(link):
            source.write_text(
                frontmatter(account="fenwick", links=[link])
                + f"# Supervisor checklist\n\n{body}\n"
            )

        first_link = "[[meetings/fenwick-call]]"
        second_link = "[[email/fenwick-mail]]"
        save(first_link)
        self.request("Draft a partner brief about the inventory handoff checklist.")
        baseline = self.drain()[0]
        self.assertEqual(baseline["stage"], "ready")
        self.assertFalse(baseline["changes"])
        save(second_link)
        draft = self.desk.state()["jobs"][0]
        change = next(
            record
            for record in draft["changes"]
            if record["title"] == "Supervisor checklist"
        )
        self.assertEqual((change["before"], change["after"]), (body, body))
        self.assertEqual(
            change["metadata"],
            [{"field": "links", "before": [first_link], "after": [second_link]}],
        )
        self.desk.action("connection", {"online": True})
        with self.assertRaisesRegex(ValueError, "refresh changed sources"):
            self.review("approve", draft, acknowledged=True)

    def test_explicit_recipients_and_imported_accounts_are_resolved_offline(self):
        mira = self.request(
            "Draft a follow-up email for Mira Vale at Larkspur Energy about the field operations pilot."
        )["jobs"][0]
        self.assertEqual(
            (mira["account"], mira["output"]["to"]),
            ("larkspur", "mira@larkspur.example"),
        )
        ambiguous = self.request("Draft a follow-up for Jules Park and Mira Vale.")
        self.assertEqual(len(ambiguous["jobs"]), 1)
        self.assertIn("Name one", ambiguous["response"]["text"])
        unknown = self.request("Draft a follow-up to unreachable@unknown.example.")
        self.assertEqual(len(unknown["jobs"]), 1)
        staged = self.desk.action(
            "add_source",
            {
                "source": "Gmail",
                "org": "Caldera Tools",
                "person": "Rhea Soto",
                "email": "rhea@caldera.example",
                "deal": "Warehouse onboarding",
                "title": "Inventory scanner kickoff",
                "body": "Rhea Soto tested the inventory scanner with her warehouse staff.",
            },
        )
        account = staged["response"]["account"]
        self.assertNotIn(account, staged["accounts"])
        self.assertFalse(any("Caldera" in r["title"] for r in staged["records"]))
        self.desk.action("connection", {"online": True})
        self.desk.action(
            "add_source",
            {
                "source": "Google Calendar",
                "org": "Caldera Tools",
                "person": "Luca Voss",
                "email": "luca@caldera.example",
                "title": "Barcode scanner trial",
                "body": "Luca Voss will discuss the barcode scanner trial with Rhea Soto.",
            },
        )
        self.desk.action("connection", {"online": False})
        self.desk = Desk(self.root)
        self.assertEqual(
            {c["email"] for c in self.desk.state()["accounts"][account]["contacts"]},
            {"rhea@caldera.example", "luca@caldera.example"},
        )
        self.request(
            "Draft a follow-up email for Luca Voss at Caldera Tools about the scanner trial, "
            "and a partner brief for Caldera Tools."
        )
        drafts = [job for job in self.drain() if job["account"] == account]
        self.assertEqual({job["kind"] for job in drafts}, {"email", "partner_brief"})
        self.assertTrue(all(job["stage"] == "ready" for job in drafts))
        followup = next(job for job in drafts if job["kind"] == "email")
        self.assertEqual(followup["output"]["to"], "luca@caldera.example")
        self.assertIn("Hi Luca,", followup["body"])
        self.assertTrue(
            all(row.get("org") == "Caldera Tools" for row in followup["pack"])
        )
        with self.assertRaisesRegex(ValueError, "Cc recipients"):
            self.review(
                "edit_email_headers",
                followup,
                to="luca@caldera.example",
                cc=["jules@fenwick.example"],
                subject="Scanner trial",
            )
        changed = self.review(
            "edit_email_headers",
            followup,
            to="rhea@caldera.example",
            cc=["luca@caldera.example"],
            subject="Scanner trial",
        )
        self.assertEqual(
            next(j for j in changed["jobs"] if j["id"] == followup["id"])["stage"],
            "queued",
        )
        updated = next(j for j in self.drain() if j["id"] == followup["id"])
        self.assertEqual(updated["stage"], "ready")
        self.assertIn("Hi Rhea,", updated["body"])
        self.assertEqual(updated["output"]["subject"], "Scanner trial")
        self.assertEqual(updated["output"]["cc"], ["luca@caldera.example"])
        self.desk.action("connection", {"online": True})
        delivered = self.review("approve", updated, acknowledged=True)
        payload = next(
            json.loads(row["payload"])
            for row in delivered["outbox"]
            if row["job"] == updated["id"] and row["destination"] == "Gmail drafts"
        )
        self.assertEqual(
            (payload["to"], payload["cc"], payload["subject"]),
            ("rhea@caldera.example", ["luca@caldera.example"], "Scanner trial"),
        )

    def test_long_section_restart_and_all_compound_outputs(self):
        self.request(
            "Draft a white paper, sales deck, partner brief, positioning, task and CRM note."
        )
        for _ in range(70):
            self.desk.tick()
            saved = next(
                j for j in self.desk.state()["jobs"] if j["kind"] == "white_paper"
            )
            if any(part["stage"] == "ready" for part in saved.get("section_work", [])):
                break
        else:
            self.fail("The section checkpoint should be persisted during drafting.")
        self.assertEqual(saved["stage"], "drafting")
        self.desk = Desk(self.root)
        reopened = next(j for j in self.desk.state()["jobs"] if j["id"] == saved["id"])
        self.assertEqual(reopened["section_work"], saved["section_work"])
        jobs = self.drain()
        self.assertEqual(
            {job["kind"] for job in jobs},
            {"white_paper", "deck", "partner_brief", "messaging", "task", "crm_note"},
        )
        self.assertTrue(all(job["stage"] == "ready" for job in jobs))
        deck = next(j for j in jobs if j["kind"] == "deck")
        filename, _, body = self.desk.export(deck["id"], "pptx")
        self.assertTrue(filename.endswith(".pptx"))
        self.assertTrue(body.startswith(b"PK"))
        self.assertFalse(self.desk.state()["outbox"])


if __name__ == "__main__":
    unittest.main()
