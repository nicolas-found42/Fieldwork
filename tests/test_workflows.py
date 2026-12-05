"""Exercise the desk's offline-first workflow through its public actions."""

import json
import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from desk import Desk
from evaluation import email_edit_count
from followup_edit import edit_sources, grounded_sentences
from harness import Harness, score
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

    def test_delayed_voice_request_cannot_enter_a_new_work_session(self):
        prompt = "Draft a follow-up email about the inventory handoff."
        self.desk.action("session", {"active": False})
        with self.assertRaisesRegex(ValueError, "work session changed"):
            self.request(prompt, input="voice", session=self.session_id)
        current = self.desk.action("session", {"active": True})["session"]
        with self.assertRaisesRegex(ValueError, "work session changed"):
            self.request(prompt, input="voice", session=self.session_id)
        self.assertFalse(self.desk.state()["jobs"])
        self.assertFalse(self.desk.state()["notes"])

        result = self.request(prompt, input="voice", session=current)
        self.assertEqual(result["jobs"][0]["account"], "fenwick")
        self.assertTrue(
            any(note["session"] == current and note["input"] == "voice" for note in result["notes"])
        )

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

    def test_natural_followup_intake_and_research_for_a_new_account(self):
        staged = self.desk.action(
            "add_source",
            {
                "source": "Meeting transcripts",
                "source_id": "safety-handbook-call",
                "org": "Willow Bindery",
                "person": "Sam Simms",
                "email": "sam@willow.example",
                "title": "Safety handbook consultation",
                "body": (
                    "Sam: The press checklist starts with the paper feed station.\n"
                    "Alex: I'll provide the operator's checklist on Thursday.\n"
                    "Sam: I will collect feedback once the operators try it."
                ),
            },
        )
        account = staged["response"]["account"]
        self.desk.action("connection", {"online": True})
        self.desk.action("connection", {"online": False})

        fresh = self.request(
            "Thank Sam Simms for the walkthrough and ask about the operator checklist.",
            account=account,
        )
        self.assertEqual([job["kind"] for job in fresh["jobs"]], ["email"])
        job = self.drain()[0]
        self.assertEqual(job["stage"], "ready")
        self.assertTrue(job["offline_completed"])
        self.assertEqual(job["output"]["to"], "sam@willow.example")
        self.assertTrue(job["output"]["source_ids"])
        self.assertFalse(self.desk.state()["outbox"])

        looked_up = self.request(
            "What did Sam agree to about the press checklist in the email thread?",
            account=account,
        )
        self.assertEqual(len(looked_up["jobs"]), 1)
        self.assertEqual(looked_up["response"]["kind"], "research")

        paused = self.request(
            "Don't draft an email or a presentation. Just save this decision: the pilot stays paused.",
            account=account,
        )
        self.assertEqual(len(paused["jobs"]), 1)
        self.assertIn("notebook", paused["response"]["text"])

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

    def test_section_editor_checkpoint_survives_restart_without_reediting_good_slides(
        self,
    ):
        self.desk = Desk(self.root, writer_mode="auto")
        queued = self.request(
            "Create a sales deck for the dock workflow. Show what goes wrong."
        )["jobs"][0]
        heading = "Current workflow"
        revised = []

        def local_draft(harness, account, kind, data, limits, role, **options):
            if "selected_sections" not in data:
                return options["seed"]
            self.assertEqual(role, "editor")
            self.assertEqual(data["selected_sections"], [heading])
            used = [data["body"], *data["completed_section_copy"]]
            for statement in harness.statement_options(account, kind, data):
                line = f"{statement['text']} [[{statement['source_id']}]]"
                if all(line not in body for body in used):
                    revised.append(line)
                    draft = data["body"].replace(
                        "Speaker notes:", f"- {line}\n\nSpeaker notes:", 1
                    )
                    return f"## {heading}\n\n{draft}"
            self.fail("The release fixture has no unused grounded evidence.")

        def critique(_harness, _account, _kind, data, *, section=None):
            if section != heading:
                return []
            return [
                score(
                    "Structure and request coverage",
                    []
                    if revised and revised[-1] in data["body"]
                    else ["Explain the observed problem."],
                    heading,
                )
            ]

        with (
            patch.object(
                Harness, "local_model", autospec=True, side_effect=local_draft
            ),
            patch.object(Harness, "critique", autospec=True, side_effect=critique),
        ):
            for _ in range(30):
                self.desk.tick()
                job = next(
                    row
                    for row in self.desk.state()["jobs"]
                    if row["id"] == queued["id"]
                )
                if any(
                    part.get("previous_revision")
                    for part in job.get("section_work", [])
                ):
                    break
            else:
                self.fail(
                    "The substantive editor candidate did not reach a durable checkpoint."
                )
            self.assertEqual(len(revised), 1)
            before = job["section_work"][0]
            self.assertEqual(before["stage"], "ready")
            self.desk = Desk(self.root, writer_mode="auto")
            reopened = next(
                row for row in self.desk.state()["jobs"] if row["id"] == queued["id"]
            )
            self.assertEqual(reopened["section_work"], job["section_work"])
            finished = next(row for row in self.drain() if row["id"] == queued["id"])
        self.assertEqual(finished["stage"], "ready")
        self.assertEqual(len(revised), 1)
        self.assertEqual(finished["section_work"][0], before)
        self.assertIn(revised[0], finished["body"])
        self.assertFalse(
            any("previous_revision" in part for part in finished["section_work"])
        )

    def quality_email(self, *, transcript=None):
        self.desk = Desk(self.root, writer_mode="auto")
        self.quality_source = {
            "source": "Meeting transcripts",
            "source_id": "warehouse-checklist",
            "org": "Maple Finish",
            "person": "Nadia Parks",
            "email": "nadia@maple.example",
            "title": "Warehouse checklist call",
            "body": transcript
            or (
                "Nadia: Thanks for explaining the checklist.\n"
                "Alex: I'll send the warehouse checklist on Thursday.\n"
                "Nadia: I'll return the signed order on Friday."
            ),
        }
        staged = self.desk.action("add_source", self.quality_source)
        account = staged["response"]["account"]
        self.desk.action("connection", {"online": True})
        self.desk.action("connection", {"online": False})
        self.request(
            "Draft a follow-up email to Nadia Parks about the checklist.",
            account=account,
        )
        with patch("harness.generate", side_effect=self.quality_response):
            job = self.drain()[0]
        self.assertEqual(job["stage"], "ready", job.get("issue"))
        self.assertIn("I'll send the warehouse checklist on Thursday.", job["body"])
        self.assertTrue(
            any(step["stage"] == "follow-up evidence review" for step in job["trace"])
        )
        with self.desk.tx() as db:
            self.assertIn(
                "followup_review", json.loads(self.desk.job(db, job["id"])["data"])
            )
        return job

    def quality_response(self, payload, **options):
        state = json.loads(payload["prompt"])
        instruction = payload["system"]
        span = next(
            item["span"]
            for record in state["source_records"]
            for item in record["spans"]
            if "I'll send the warehouse checklist" in item["text"]
        )
        fields = payload["format"]["required"]
        if "points" in fields:
            return json.dumps(
                {
                    "points": [
                        {
                            "point": "Alex sends the checklist on Thursday.",
                            "references": [span],
                            "importance": "essential",
                        }
                    ]
                }
            )
        if "sentences" in fields:
            return json.dumps(
                {
                    "sentences": [
                        {
                            "text": "Thanks for the call.",
                            "paragraph": 1,
                            "references": [],
                        },
                        {
                            "text": "I'll send the warehouse checklist on Thursday.",
                            "paragraph": 2,
                            "references": [span],
                        },
                    ]
                }
            )
        if "citations" in fields:
            # A separate writer can still acquire a database lock while the worker calls Ollama.
            with closing(sqlite3.connect(self.desk.path, timeout=0.1)) as db:
                db.execute("begin immediate")
                self.assertEqual(
                    db.execute("select count(*) from outbox").fetchone()[0], 0
                )
                db.rollback()
            return json.dumps(
                {
                    "citations": [
                        {
                            "sentence": row["sentence"],
                            "references": [
                                next(
                                    item["span"]
                                    for record in state["source_records"]
                                    for item in record["spans"]
                                    if "I'll return the signed order" in item["text"]
                                )
                                if "return the signed order" in row["text"]
                                else span
                            ],
                        }
                        for row in state["sentences"]
                    ]
                }
            )
        if "verdicts" in fields:
            return json.dumps(
                {
                    **{key: [] for key in fields if key != "verdicts"},
                    **(
                        {
                            "coverage": [
                                {"point": point["point_id"], "sentences": [2]}
                                for point in state.get("evidence_points", [])
                                if point["importance"] == "essential"
                            ]
                        }
                        if "coverage" in fields
                        else {}
                    ),
                    "verdicts": [
                        {
                            "sentence": row["sentence"],
                            "status": "contradicted"
                            if "purchase order" in row["text"]
                            else "supported",
                        }
                        for row in state["sentences"]
                    ],
                }
            )
        self.fail(f"Unexpected model instruction {instruction[:70]!r}")

    def test_edited_followup_keeps_the_author_across_a_qualified_multiline_turn(self):
        original = self.quality_email(
            transcript=(
                "Nadia (customer): Thanks for explaining the checklist. "
                "Alex, account lead: The access review happened before the field managers could meet.\n"
                "The question about public documents came after the private process discussion.\n"
                "I'll send the warehouse checklist on Thursday. "
                "Nadia (customer): I'll return the signed order on Friday."
            )
        )
        copy = "Hi Nadia,\n\nI'll email the warehouse checklist on Thursday.\n\nThanks,\nAlex"
        queued = self.review("edit", original, body=copy)["jobs"][0]
        self.assertEqual(queued["stage"], "verifying")
        with patch("harness.generate", side_effect=self.quality_response):
            checked = self.drain()[0]
        self.assertEqual((checked["stage"], checked["body"]), ("ready", copy))
        self.desk.action("connection", {"online": True})
        with patch(
            "harness.generate", side_effect=AssertionError("Approve uses the receipt")
        ):
            approved = self.review("approve", checked, acknowledged=True)
        gmail = next(
            row for row in approved["outbox"] if row["destination"] == "Gmail drafts"
        )
        self.assertEqual(json.loads(gmail["payload"])["body"], copy)

    def test_review_evidence_filters_organization_and_keeps_owners_separate(self):
        records = [
            {
                "id": "maple-transcript",
                "org": "Maple Finish",
                "source": "Meeting transcripts",
                "body": (
                    "Alex (seller): We should talk about procurement before next week's meeting.\n"
                    "I have already collected the supporting notes. "
                    "Nadia, operations lead: I'll send the checklist on Tuesday at noon. "
                    "Alex (seller): Both teams agreed to hold the planned review on Thursday."
                ),
            },
            {
                "id": "local-meeting-note",
                "org": "maple finish",
                "source": "HubSpot",
                "body": "Alex agreed to email the pilot checklist on Tuesday at noon.",
            },
            {
                "id": "unrelated-org",
                "org": "Juniper",
                "source": "Meeting transcripts",
                "body": "Alex: I'll provide the unapproved commercial terms on Tuesday at noon.",
            },
        ]
        (_, index), transcripts = edit_sources(records, "Maple Finish")
        self.assertNotIn("unrelated-org", {row[0] for row in index.values()})
        by_text = {
            "nadia": next(
                n for n, (_, t) in index.items() if "Nadia, operations lead:" in t
            ),
            "alex": next(
                n for n, (_, t) in index.items() if "I have already collected" in t
            ),
            "both": next(n for n, (_, t) in index.items() if "Both teams" in t),
            "note": next(
                n
                for n, (identity, _) in index.items()
                if identity == "local-meeting-note"
            ),
        }
        for claim, source in (
            ("I'll send the checklist on Tuesday at noon.", "nadia"),
            ("I'll hold the planned review on Thursday.", "both"),
            ("We will send the checklist on Tuesday at noon.", "nadia"),
        ):
            with (
                self.subTest(claim=claim),
                self.assertRaisesRegex(ValueError, "unsupported commitment"),
            ):
                # Supply the other actor's exact turn and a separate unrelated Alex turn.
                grounded_sentences(
                    [claim],
                    {1: [by_text[source], by_text["alex"]]},
                    index,
                    "Nadia Parks",
                    transcripts,
                )
        with self.assertRaisesRegex(ValueError, "borrows tuesday"):
            grounded_sentences(
                ["I'll email the pilot checklist on Tuesday."],
                {1: [by_text["nadia"], by_text["both"]]},
                {
                    **index,
                    by_text["both"]: (
                        "maple-transcript",
                        "Alex (seller): I'll email the pilot checklist on Thursday.",
                    ),
                },
                "Nadia Parks",
                transcripts,
            )
        for claim, source in (
            ("We will hold the planned review on Thursday.", "both"),
            ("I'll email the pilot checklist on Tuesday at 12 PM.", "note"),
            ("She will send the checklist on Tuesday at 12 p.m.", "nadia"),
        ):
            with self.subTest(claim=claim):
                self.assertTrue(
                    grounded_sentences(
                        [claim],
                        {1: [by_text[source]]},
                        index,
                        "Nadia Parks",
                        transcripts,
                    )[1]
                )

    def test_reviewed_followup_preserves_safe_edit_and_approves_without_inference(self):
        original = self.quality_email()
        with patch(
            "harness.generate", side_effect=AssertionError("Unexpected model call")
        ):
            same = self.review("edit", original, body=original["body"])["jobs"][0]
            self.assertEqual(same["stage"], "ready")

        copy = "Hello Nadia,\n\nI'll email the warehouse checklist on Thursday.\n\nBest,\nAlex"
        queued = self.review("edit", same, body=copy)["jobs"][0]
        self.assertEqual((queued["stage"], queued["body"]), ("verifying", copy))
        self.assertEqual(
            self.desk.state()["metrics"]["time_to_ready"]["email"]["count"], 1
        )
        self.desk.action("connection", {"online": True})
        with self.assertRaisesRegex(ValueError, "available for review"):
            self.review("approve", queued, acknowledged=True)
        self.assertFalse(self.desk.state()["outbox"])

        # Simulate a restart between saving and verification.
        self.desk = Desk(self.root, writer_mode="auto")
        with patch("harness.generate", side_effect=self.quality_response) as inference:
            checked = self.drain()[0]
        self.assertEqual(inference.call_count, 2)
        self.assertEqual((checked["stage"], checked["body"]), ("ready", copy))
        self.assertEqual(
            checked["output"]["source_ids"], original["output"]["source_ids"]
        )
        with patch(
            "harness.generate",
            side_effect=AssertionError("Approval must use its receipt"),
        ):
            approved = self.review("approve", checked, acknowledged=True)
        gmail = next(
            row for row in approved["outbox"] if row["destination"] == "Gmail drafts"
        )
        payload = json.loads(gmail["payload"])
        self.assertEqual(payload["body"], copy)
        self.assertEqual(payload["source_ids"], checked["output"]["source_ids"])
        changed, total = email_edit_count(original["body"], copy)
        self.assertEqual(
            approved["metrics"]["edit_size"],
            {"numerator": changed, "denominator": total, "rate": changed / total},
        )
        self.assertEqual(approved["edits"][0]["before"], original["body"])
        self.assertEqual(approved["edits"][0]["after"], copy)

    def test_reviewed_followup_with_unknown_claims_stays_blocked(self):
        job = self.quality_email()
        self.desk.action("connection", {"online": True})
        for copy, issue, calls in (
            (
                "I'll send the warehouse checklist on Friday.",
                "outside its supporting evidence",
                1,
            ),
            (
                "Harper Kim will send the warehouse checklist.",
                "without supporting evidence",
                1,
            ),
            ("I'll send the purchase order on Thursday.", "is contradicted", 2),
            (
                "I'll return the signed order on Friday.",
                "unsupported commitment to the sender",
                1,
            ),
            (
                "I'll send 2,400 checklists on Thursday.",
                "outside its supporting evidence",
                1,
            ),
        ):
            with self.subTest(copy=copy):
                queued = self.review(
                    "edit", job, body=f"Hi Nadia,\n\n{copy}\n\nThanks,\nAlex"
                )
                self.assertEqual(queued["jobs"][0]["stage"], "verifying")
                with patch(
                    "harness.generate", side_effect=self.quality_response
                ) as inference:
                    job = self.drain()[0]
                self.assertEqual(inference.call_count, calls)
                self.assertEqual(job["stage"], "blocked")
                self.assertIn(issue, job["issue"])
                self.assertIn(copy, job["body"])
                with self.assertRaisesRegex(ValueError, "clear verification"):
                    self.review("approve", job, acknowledged=True)
                self.assertEqual(self.desk.state()["outbox"], [])

    def test_reviewed_followup_uses_pinned_verifier_and_preserves_copy_when_unavailable(
        self,
    ):
        job = self.quality_email()
        config = {
            "roles": {"verifier": "ollama:qwen3:0.6b"},
            "model_digests": {"qwen3:0.6b": "local-pinned-digest"},
        }
        (self.root / "harness.json").write_text(json.dumps(config), encoding="utf-8")
        self.desk = Desk(self.root, writer_mode="auto")
        copy = "Hi Nadia,\n\nI'll email the warehouse checklist on Thursday.\n\nThanks,\nAlex"
        self.review("edit", job, body=copy)
        with patch(
            "harness.generate", side_effect=OSError("Local model did not respond")
        ) as inference:
            held = self.drain()[0]
        self.assertEqual(inference.call_args.args[0]["model"], "qwen3:0.6b")
        self.assertEqual(
            inference.call_args.kwargs["expected_digest"], "local-pinned-digest"
        )
        self.assertIn("Edit saved. Verification requires review.", held["issue"])
        self.assertIn("Local model did not respond", held["issue"])
        self.assertEqual((held["stage"], held["body"]), ("blocked", copy))
        self.assertEqual(self.desk.state()["outbox"], [])

        # Saving the held copy again retries after the local model is back.
        queued = self.review("edit", held, body=copy)["jobs"][0]
        self.assertEqual(queued["stage"], "verifying")
        with patch("harness.generate", side_effect=self.quality_response) as inference:
            checked = self.drain()[0]
        self.assertEqual(inference.call_count, 2)
        for call in inference.call_args_list:
            self.assertEqual(call.args[0]["model"], "qwen3:0.6b")
            self.assertEqual(call.kwargs["expected_digest"], "local-pinned-digest")
        self.assertNotIn("issue", checked)
        self.assertEqual((checked["stage"], checked["body"]), ("ready", copy))

    def test_reviewed_followup_rechecks_source_changes_before_approval(self):
        job = self.quality_email()
        copy = "Hi Nadia,\n\nI'll email the warehouse checklist on Thursday.\n\nThanks,\nAlex"
        self.review("edit", job, body=copy)
        self.desk.action("connection", {"online": True})

        def changed_source(payload, **options):
            response = self.quality_response(payload, **options)
            if payload["system"].startswith("Find supporting evidence for fixed"):
                self.desk.action(
                    "add_source",
                    {
                        **self.quality_source,
                        "body": "Alex: The warehouse checklist is now due Monday.",
                    },
                )
            return response

        with patch("harness.generate", side_effect=changed_source):
            checked = self.drain()[0]
        self.assertEqual(checked["stage"], "ready")
        self.assertEqual(checked["body"], copy)
        self.assertEqual(self.desk.state()["edits"][0]["after"], copy)
        self.assertTrue(checked["changes"])
        with self.assertRaisesRegex(ValueError, "refresh changed sources"):
            self.review("approve", checked, acknowledged=True)
        self.assertEqual(self.desk.state()["outbox"], [])


if __name__ == "__main__":
    unittest.main()
