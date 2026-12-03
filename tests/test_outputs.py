"""Check the actual bytes and mock destination operations produced for review items."""

import json
import posixpath
import unittest
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from outputs import (
    OUTPUTS,
    approval_payloads,
    export_artifact,
    normalize_email_headers,
    output_metadata,
)

ACCOUNT = {
    "email": "jules@fenwick.example",
    "org": "Fenwick Supply",
    "deal": "Warehouse trial",
}
PACK = [{"id": "fenwick-call"}, {"id": "fenwick-deal"}, {"id": "fenwick-call"}]
BODIES = {
    "email": (
        "Hi Jules,\n\nThe review is ready. I’ll send the rate sheet by Friday.\n"
        "I’ll send the rate sheet by Friday. Jules said, “I will share an update.”\n"
        "I’ll send the brief by email. I’ll schedule the meeting on 2026-12-09."
    ),
    "brief": "# Internal brief\n\n## Discussion\n\nCafé & operations <review>.",
    "partner_brief": "# Partner brief\n\n## Discussion\n\nCoordinate with the partner.",
    "white_paper": "# White paper\n\n## Findings\n\nCafé & operations (review).",
    "deck": (
        "# Warehouse trial\n\n## Trial overview\n\n- Send checklist.\n"
        "\nSpeaker notes: Reference the test summary.\nFirst note continuation.\n\n"
        "## Next steps\n\n- Ask about timing.\n\n**Speaker notes**\nKeep dates open."
    ),
    "messaging": "# Positioning\n\nChecklist trial.",
    "task": "# Tasks\n- Task: Share checklist | Due: Friday | Owner: Alex [[fenwick-call]]",
    "crm_note": "# CRM note\n\n## Account update\n\n- Trial remains open. [[fenwick-deal]]",
}


def draft(kind, body=None, title=None):
    job = {
        "kind": kind,
        "title": title or OUTPUTS[kind].label,
        "body": body or BODIES[kind],
        "pack": PACK,
    }
    job["output"] = output_metadata(kind, ACCOUNT, job["title"], job["body"], PACK)
    return job


class Outputs(unittest.TestCase):
    def open_package(self, content):
        package = ZipFile(BytesIO(content))
        self.addCleanup(package.close)
        self.assertIsNone(package.testzip())
        names = set(package.namelist())
        for name in names:
            xml = ET.fromstring(package.read(name))
            if name.endswith(".rels"):
                directory, _ = name.split("_rels/")
                for relationship in xml:
                    path = posixpath.normpath(directory + relationship.get("Target"))
                    self.assertIn(path, names)
            if name == "[Content_Types].xml":
                for part in xml:
                    if path := part.get("PartName"):
                        self.assertIn(path.lstrip("/"), names)
        return package

    def test_every_output_declares_formats_and_destination(self):
        for kind, contract in OUTPUTS.items():
            with self.subTest(kind=kind):
                job = draft(kind)
                destinations = approval_payloads(job, ACCOUNT)
                self.assertIn(contract.destination, destinations)
                self.assertEqual(destinations["Taming the Dragon"]["body"], job["body"])
                for payload in destinations.values():
                    self.assertEqual(payload["mode"], "simulated")
                    self.assertEqual(payload["source_ids"], job["output"]["source_ids"])
                for format in contract.formats:
                    filename, mime, data = export_artifact(job, format)
                    self.assertTrue(filename.endswith("." + format))
                    self.assertTrue(mime)
                    self.assertTrue(data)
                    if format == "md":
                        for source in job["output"]["source_ids"]:
                            self.assertIn(f"[[{source}]]", data.decode())

    def test_email_renders_headers_and_derives_only_author_commitments(self):
        email = draft("email")
        outputs = approval_payloads(email, ACCOUNT)
        gmail = outputs["Gmail drafts"]
        self.assertEqual(
            (gmail["operation"], gmail["to"], gmail["cc"], gmail["subject"]),
            (
                "create_draft",
                ACCOUNT["email"],
                [],
                "Follow-up email",
            ),
        )
        tasks = outputs["Taming the Dragon"]["tasks"]
        self.assertEqual(
            [(task["title"], task["due"], task["owner"]) for task in tasks],
            [
                ("Send the rate sheet", "Friday", "self"),
                ("Send the brief by email", "", "self"),
                ("Schedule the meeting", "2026-12-09", "self"),
            ],
        )
        markdown = export_artifact(email, "md")[2].decode()
        self.assertIn(
            "To: jules@fenwick.example\nCc: \nSubject: Follow-up email\n\n", markdown
        )
        sent = approval_payloads(email, ACCOUNT, send_email=True)
        self.assertEqual(sent["Gmail sent"]["operation"], "send_email")
        self.assertEqual(sent["Gmail sent"]["mode"], "simulated")

    def test_explicit_tasks_and_crm_copies_are_structured(self):
        tasks_job = draft("task")
        tasks = approval_payloads(tasks_job, ACCOUNT)
        self.assertEqual(
            tasks["HubSpot tasks"]["tasks"], tasks["Taming the Dragon"]["tasks"]
        )
        self.assertEqual(
            tasks["HubSpot tasks"]["tasks"],
            [
                {
                    "title": "Share checklist",
                    "due": "Friday",
                    "owner": "Alex",
                    "source_ids": ["fenwick-call"],
                },
            ],
        )
        self.assertEqual(
            json.loads(export_artifact(tasks_job, "json")[2])["tasks"],
            tasks["HubSpot tasks"]["tasks"],
        )
        crm = draft("crm_note")
        record = approval_payloads(crm, ACCOUNT)["HubSpot notes"]
        self.assertEqual(record["deal"], "Warehouse trial")
        self.assertEqual(record["source_ids"], ["fenwick-deal"])
        self.assertEqual(
            record["notes"],
            [{"text": "Trial remains open.", "source_ids": ["fenwick-deal"]}],
        )
        self.assertEqual(
            json.loads(export_artifact(crm, "json")[2])["notes"], record["notes"]
        )

    def test_email_header_edits_use_only_local_contacts_and_a_single_line_subject(self):
        account = {
            **ACCOUNT,
            "contacts": [
                {"person": "Rae Chen", "email": "rae@fenwick.example"},
                {"person": "Jules Park", "email": "Jules@fenwick.example"},
            ],
        }
        overrides = {
            "to": "JULES@fenwick.example",
            "cc": ["rae@fenwick.example"],
            "subject": " Inventory checklist review ",
        }
        job = draft("email")
        job["email_headers"] = normalize_email_headers(account, job["title"], overrides)
        job["output"] = output_metadata(
            "email",
            account,
            job["title"],
            job["body"],
            PACK,
            headers=job["email_headers"],
        )
        self.assertEqual(len(job["output"]["recipient_options"]), 2)
        sent = approval_payloads(job, account)["Gmail drafts"]
        self.assertEqual(sent["to"], "jules@fenwick.example")
        self.assertEqual(sent["cc"], ["rae@fenwick.example"])
        self.assertEqual(sent["subject"], "Inventory checklist review")
        exported = export_artifact(job, "md")[2].decode()
        self.assertIn(
            "Cc: rae@fenwick.example\nSubject: Inventory checklist review\n", exported
        )
        for bad in (
            {"to": "elsewhere@example.com"},
            {"cc": ["elsewhere@example.com"]},
            {"cc": ["jules@fenwick.example"]},
            {"cc": ["rae@fenwick.example", "RAE@fenwick.example"]},
            {"subject": ""},
            {"subject": "Subject\nBcc: elsewhere@example.com"},
            {"subject": "Link [[fenwick-call]]"},
            {"subject": "x" * 201},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_email_headers(account, job["title"], {**overrides, **bad})
        with self.assertRaisesRegex(ValueError, "Cc recipients"):
            approval_payloads(job, ACCOUNT)
        with self.assertRaisesRegex(ValueError, "recipient email address"):
            approval_payloads(draft("email"), {"email": ""})

    def test_gmail_copy_and_email_export_body_omit_internal_source_markers(self):
        body = "Hi Jules,\n\nThe checklist is ready. [[fenwick-call]]\n\nThanks,\nAlex"
        job = draft("email", body=body)
        approved = approval_payloads(job, ACCOUNT)
        gmail = approved["Gmail drafts"]
        self.assertEqual(gmail["body"], body.replace(" [[fenwick-call]]", ""))
        self.assertEqual(gmail["source_ids"], ["fenwick-call"])
        self.assertEqual(approved["Taming the Dragon"]["body"], body)
        message, references = export_artifact(job, "md")[2].decode().split("## Sources")
        self.assertNotIn("[[", message)
        self.assertIn("[[fenwick-call]]", references)

    def test_word_package_preserves_unicode_special_characters_and_sources(self):
        filename, _, content = export_artifact(
            draft("brief", title='Ops Café: / "Demo"'), "docx"
        )
        self.assertEqual(filename, "ops-cafe-demo.docx")
        package = self.open_package(content)
        word = ET.fromstring(package.read("word/document.xml"))
        text = " ".join(word.itertext())
        self.assertIn("Café & operations <review>.", text)
        self.assertIn("[[fenwick-deal]]", text)

    def test_deck_round_trip_contains_editable_slides_and_speaker_notes(self):
        _, _, content = export_artifact(draft("deck"), "pptx")
        package = self.open_package(content)
        slide = ET.fromstring(package.read("ppt/slides/slide1.xml"))
        self.assertIn("• Send checklist.", " ".join(slide.itertext()))
        for index, notes in enumerate(
            ["Reference the test summary.", "Keep dates open."], 1
        ):
            parsed = ET.fromstring(
                package.read(f"ppt/notesSlides/notesSlide{index}.xml")
            )
            self.assertIn(notes, " ".join(parsed.itertext()))
        source_slide = ET.fromstring(package.read("ppt/slides/slide3.xml"))
        self.assertIn("fenwick-deal", " ".join(source_slide.itertext()))

    def test_pdf_cross_reference_points_to_valid_objects_across_pages(self):
        body = "# White paper\n\n" + "\n".join(
            f"Finding {index}: café" for index in range(92)
        )
        _, mime, content = export_artifact(draft("white_paper", body=body), "pdf")
        self.assertEqual(mime, "application/pdf")
        self.assertIn(b"/Count 3", content)
        xref_offset = int(content.rsplit(b"startxref\n", 1)[1].splitlines()[0])
        xref = content[xref_offset:].splitlines()
        self.assertEqual(xref[0], b"xref")
        for index, reference in enumerate(xref[3 : xref.index(b"trailer")], 1):
            offset = int(reference[:10])
            self.assertTrue(content[offset:].startswith(f"{index} 0 obj".encode()))
        multilingual = draft("white_paper", body="# 客戶資料")
        self.assertNotIn("pdf", multilingual["output"]["formats"])
        self.assertIn("pdf", multilingual["output"]["unavailable_formats"])
        with self.assertRaisesRegex(ValueError, "Download the Word file"):
            export_artifact(multilingual, "pdf")
        self.assertTrue(export_artifact(multilingual, "docx")[2])

    def test_empty_and_unsupported_exports_fail_locally(self):
        job = draft("email")
        with self.assertRaisesRegex(ValueError, "format is unavailable"):
            export_artifact(job, "pptx")
        with self.assertRaisesRegex(ValueError, "no content"):
            export_artifact({**job, "body": " "}, "md")


if __name__ == "__main__":
    unittest.main()
