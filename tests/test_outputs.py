"""Check the actual bytes and mock destination operations produced for review items."""

import json
import posixpath
import re
import unittest
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from outbound_adapters import artifact
from outputs import (
    OUTPUTS,
    approval_payloads,
    export_artifact,
    normalize_email_headers,
    output_metadata,
)
from renders import render_document, render_pdf

ACCOUNT = {
    "email": "jules@fenwick.example",
    "org": "Fenwick Supply",
    "deal": "Warehouse trial",
}
PACK = [
    {
        "id": "fenwick-call",
        "title": "Warehouse trial call",
        "source": "Meeting transcripts",
    },
    {"id": "fenwick-deal", "title": "Inventory trial record", "source": "HubSpot"},
    {
        "id": "fenwick-call",
        "title": "Warehouse trial call",
        "source": "Meeting transcripts",
    },
]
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
    def test_narrative_docx_and_pdf_join_soft_lines_and_keep_explicit_breaks(self):
        markdown = (
            "# Review\n\nFirst grounded fact. [1]\nSecond grounded fact. [2]  \n"
            "An explicit break.\\\nAnother explicit break.\n\n"
            "- First list item\n- Second list item\n\n"
            "1. First ordered entry\n2. Second ordered entry"
        )
        package = self.open_package(render_document(markdown, source_ids=("a", "b")))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        tree = ET.fromstring(package.read("word/document.xml"))
        paragraphs = tree.findall(".//w:p", ns)
        self.assertEqual(len(paragraphs), 6)
        self.assertEqual(
            paragraphs[1].find("w:r/w:t", ns).text,
            "First grounded fact. [1] Second grounded fact. [2]",
        )
        self.assertEqual(len(paragraphs[1].findall("w:r/w:br", ns)), 2)
        self.assertTrue(package.read("docProps/custom.xml"))
        pdf = render_pdf(markdown, source_ids=("a", "b"))
        for rendered in (
            "First grounded fact. [1] Second grounded fact. [2]",
            "An explicit break.",
            "Another explicit break.",
        ):
            self.assertIn(rendered.encode().hex().encode(), pdf)
        self.assertIn(b"/Subject <", pdf)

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

    def test_pdf_exports_structured_reading_order_across_pages(self):
        paragraphs = "\n\n".join(f"Paragraph {i}." for i in range(48))
        pdf = render_pdf(f"# Review\n\n{paragraphs}\n\n## Actions\n\n- First\n- Second\n\n1. Third")
        self.assertIn(b"/Lang (en)", pdf)
        self.assertIn(b"/Marked true", pdf)
        self.assertIn(b"/DisplayDocTitle true", pdf)
        self.assertIn("Review".encode("utf-16-be").hex().encode(), pdf)
        roles = re.findall(rb"/Type /StructElem /S /(\w+)", pdf)
        self.assertEqual(roles, [b"Document", b"H1", *([b"P"] * 48), b"H2",
                                 b"L", b"LI", b"LBody", b"LI", b"LBody", b"L", b"LI", b"LBody"])
        self.assertIn(b"/ListNumbering /Disc", pdf)
        self.assertIn(b"/ListNumbering /Decimal", pdf)
        self.assertEqual(re.findall(rb"/StructParents (\d+)", pdf), [b"0", b"1", b"2"])
        self.assertEqual(pdf.count(b" BDC"), 53)
        self.assertEqual(pdf.count(b"/Type /MCR"), 53)

    def test_word_uses_native_numbering_for_authored_steps(self):
        package = self.open_package(render_document("# Review\n\n3. First\n4. Second\n\n8) Third\n\n- Fourth"))
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        ns = {"w": w}
        document = ET.fromstring(package.read("word/document.xml"))
        steps = document.findall(".//w:p[w:pPr]", ns)[1:]
        self.assertEqual([step.find("w:r/w:t", ns).text for step in steps],
                         ["First", "Second", "Third", "Fourth"])
        self.assertEqual([step.find("w:pPr/w:numPr/w:numId", ns).get(f"{{{w}}}val") for step in steps],
                         ["2", "2", "3", "1"])
        numbering = ET.fromstring(package.read("word/numbering.xml"))
        self.assertEqual([i.get(f"{{{w}}}val") for i in numbering.findall(".//w:startOverride", ns)], ["3", "8"])
        self.assertEqual([i.get(f"{{{w}}}val") for i in numbering.findall(".//w:lvlText", ns)], ["•", "%1.", "%1)"])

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

    def test_reported_task_owners_are_exported_without_inventing_assignments(self):
        body = (
            "# Tasks\n\n## Confirmed actions\n\n"
            "- Éva D’Arcy said they would send the inventory by Thursday, December 10. [[fenwick-call]]\n"
            "- Sam confirmed he will deposit the keys on Friday. [[fenwick-call]]\n"
            "- Mei Tan said she would upload the photos. [[fenwick-call]]\n"
            "- Devin said they would send the request if approved. [[fenwick-call]]\n"
            "- Dara said she would consider a second walkthrough. [[fenwick-call]]\n"
            "- Someone said they would publish the summary. [[fenwick-call]]\n"
            "- Pick up the proof copies. [[fenwick-call]]\n"
            "- Sam said he would pick up the proofs | Owner: Dana | Due: 2026-12-14. [[fenwick-call]]"
        )
        job = draft("task", body=body)
        tasks = job["output"]["tasks"]
        self.assertEqual(
            [(row["owner"], row["due"]) for row in tasks],
            [
                ("Éva D’Arcy", "Thursday, December 10"),
                ("Sam", "Friday"),
                ("Mei Tan", ""),
                ("", ""),
                ("", ""),
                ("", ""),
                ("", ""),
                ("Dana", "2026-12-14."),
            ],
        )
        self.assertEqual(
            tasks[0]["title"], "Éva D’Arcy said they would send the inventory"
        )
        self.assertTrue(all(row["source_ids"] == ["fenwick-call"] for row in tasks))
        self.assertEqual(json.loads(export_artifact(job, "json")[2])["tasks"], tasks)
        self.assertEqual(
            approval_payloads(job, ACCOUNT)["HubSpot tasks"]["tasks"], tasks
        )
        self.assertEqual(
            approval_payloads(job, ACCOUNT, delivery_provider="asana")["Asana tasks"][
                "tasks"
            ],
            tasks,
        )

        email = draft("email", body="Hi Jules,\n\n" + body)
        self.assertEqual(email["output"]["tasks"], [])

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
        self.assertIn("[1] Warehouse trial call (Meeting transcripts)", text)
        self.assertIn("[2] Inventory trial record (HubSpot)", text)
        self.assertNotIn("fenwick-deal", text)
        properties = ET.fromstring(package.read("docProps/custom.xml"))
        self.assertEqual(
            json.loads("".join(properties.itertext())),
            {"1": "fenwick-call", "2": "fenwick-deal"},
        )

    def test_deck_round_trip_contains_editable_slides_and_speaker_notes(self):
        _, _, content = export_artifact(draft("deck"), "pptx")
        package = self.open_package(content)
        slide = ET.fromstring(package.read("ppt/slides/slide1.xml"))
        self.assertIn("Send checklist.", " ".join(slide.itertext()))
        self.assertEqual(slide.find(".//{*}buChar").get("char"), "•")
        self.assertEqual(slide.find(".//{*}ph").get("type"), "title")
        for index, notes in enumerate(
            ["Reference the test summary.", "Keep dates open."], 1
        ):
            parsed = ET.fromstring(
                package.read(f"ppt/notesSlides/notesSlide{index}.xml")
            )
            self.assertIn(notes, " ".join(parsed.itertext()))
        source_slide = ET.fromstring(package.read("ppt/slides/slide3.xml"))
        source_text = " ".join(source_slide.itertext())
        self.assertIn("[1] Warehouse trial call (Meeting transcripts)", source_text)
        self.assertIn("[2] Inventory trial record (HubSpot)", source_text)
        self.assertNotIn("fenwick-deal", source_text)
        source_notes = ET.fromstring(package.read("ppt/notesSlides/notesSlide3.xml"))
        self.assertIn("[2] fenwick-deal", " ".join(source_notes.itertext()))

    def test_numbered_inline_citations_and_markdown_round_trip(self):
        body = (
            "# Account brief\n\n## Discussion\n\nThe pilot is open. [[fenwick-deal]] [[fenwick-call]]\n\n"
            "The next call covers the warehouse checklist. [[fenwick-call|Sales call]]"
        )
        job = draft("brief", body=body)
        exported = export_artifact(job, "md")[2].decode()
        self.assertEqual(
            exported,
            body + "\n\n## Sources\n\n- [[fenwick-deal]]\n- [[fenwick-call]]\n",
        )
        word = self.open_package(export_artifact(job, "docx")[2])
        text = " ".join(ET.fromstring(word.read("word/document.xml")).itertext())
        self.assertIn("The pilot is open. [1, 2]", text)
        self.assertIn("The next call covers the warehouse checklist. [2]", text)
        self.assertIn("[1] Inventory trial record (HubSpot)", text)
        self.assertNotIn("fenwick-deal", text)
        white_paper = draft("white_paper", body=body)
        pdf = export_artifact(white_paper, "pdf")[2]
        info = pdf.split(b"/Subject <", 1)[1].split(b">", 1)[0]
        self.assertEqual(
            json.loads(bytes.fromhex(info.decode()).decode("utf-16")),
            {"1": "fenwick-deal", "2": "fenwick-call"},
        )

    def test_outbound_office_uses_numbers_without_adding_private_source_titles(self):
        brief = draft(
            "brief", body="# Internal brief\n\nA trial is planned. [[fenwick-deal]]"
        )
        remote = approval_payloads(brief, ACCOUNT)["Drive documents"]
        self.assertIn("A trial is planned. [1]", remote["body"])
        self.assertNotIn("Inventory trial record", json.dumps(remote))
        word = self.open_package(artifact(remote))
        text = " ".join(ET.fromstring(word.read("word/document.xml")).itertext())
        self.assertIn("A trial is planned. [1]", text)
        self.assertIn("[1] Vault note", text)
        self.assertNotIn("Inventory trial record", text)
        self.assertIn("fenwick-deal", word.read("docProps/custom.xml").decode())
        deck = draft(
            "deck",
            body="# Trial\n\n## Overview\n- Confirm checklist. [[fenwick-call]]\nSpeaker notes: Describe the pilot. [[fenwick-deal]]",
        )
        remote = approval_payloads(deck, ACCOUNT)["Google Slides"]
        self.assertNotIn("Warehouse trial call", json.dumps(remote))
        self.assertEqual(remote["slides"][0]["bullets"], ["Confirm checklist. [1]"])
        package = self.open_package(artifact(remote))
        references = package.read("ppt/slides/slide2.xml").decode()
        self.assertIn("[2] Vault note", references)
        self.assertNotIn("fenwick-deal", references)
        legacy = {
            "title": "Legacy presentation",
            "kind": "deck",
            "body": "# Legacy presentation\n\n## Overview\n- Review inventory.",
            "format": "pptx",
        }
        self.assertIn(
            "Review inventory",
            self.open_package(artifact(legacy)).read("ppt/slides/slide1.xml").decode(),
        )

    def test_word_uses_heading_styles_editable_lists_and_inline_emphasis(self):
        job = draft(
            "brief", body="# Account brief\n\n## Highlights\n\n- Check **inventory**."
        )
        package = self.open_package(export_artifact(job, "docx")[2])
        word = ET.fromstring(package.read("word/document.xml"))
        levels = [
            next(iter(style.attrib.values())) for style in word.findall(".//{*}pStyle")
        ]
        self.assertEqual(levels, ["Heading1", "Heading2", "Heading2"])
        self.assertIsNotNone(word.find(".//{*}numPr"))
        formatted = word.find(".//{*}r[{*}rPr]")
        self.assertIsNotNone(formatted.find(".//{*}b"))
        self.assertEqual("".join(formatted.itertext()), "inventory")

    def test_scoped_delivery_routes_use_approved_copy_without_wikilinks(self):
        samples = (
            ("brief", "notion", "Notion", "create_page", "md"),
            ("deck", "drive", "Drive presentations", "create_presentation", "pptx"),
            ("task", "asana", "Asana tasks", "create_tasks", None),
        )
        for kind, provider, target, operation, format in samples:
            with self.subTest(kind=kind, provider=provider):
                job = {**draft(kind), "delivery_provider": provider}
                meta = output_metadata(
                    kind,
                    ACCOUNT,
                    job["title"],
                    job["body"],
                    PACK,
                    delivery_provider=provider,
                )
                self.assertIn(
                    {"provider": provider, "destination": target},
                    meta["delivery_options"],
                )
                self.assertEqual(meta["destination"], target)
                destinations = approval_payloads(job, ACCOUNT)
                self.assertEqual(destinations[target]["delivery_provider"], provider)
                self.assertEqual(destinations[target]["operation"], operation)
                self.assertEqual(destinations[target].get("format"), format)
                self.assertNotIn("[[", destinations[target]["body"])
                self.assertEqual(destinations["Taming the Dragon"]["body"], job["body"])
        with self.assertRaisesRegex(ValueError, "supported delivery destination"):
            approval_payloads(draft("brief"), ACCOUNT, delivery_provider="gmail")

    def test_speaker_notes_follow_their_slide_and_source_references_stay_separate(self):
        deck = draft(
            "deck",
            body=(
                "## Scope [[fenwick-deal]]\n- Check coverage. [[fenwick-call]]\n"
                "### Speaker notes\nKeep the scope narrow. [[fenwick-call]]\n"
                "## Questions\n- Confirm the review agenda.\n**Speaker notes**: Leave time for discussion."
            ),
        )
        first, second = deck["output"]["slides"]
        self.assertEqual(
            first,
            {
                "title": "Scope",
                "bullets": ["Check coverage."],
                "notes": "Keep the scope narrow.",
                "source_ids": ["fenwick-deal", "fenwick-call"],
            },
        )
        self.assertEqual(second["notes"], "Leave time for discussion.")
        for slide in approval_payloads(deck, ACCOUNT)["Google Slides"]["slides"]:
            self.assertNotIn("source_ids", slide)

    def test_code_examples_and_placeholder_rows_do_not_become_tasks(self):
        job = draft(
            "task",
            body=(
                "# Tasks\n\n```text\n- Task: Delete sample data.\n```\n"
                "- Confirm what should be included in this section.\n"
                "- I will send the checklist by Friday. [[fenwick-call]]\n"
                "> I will send the separate contract by Monday.\n"
            ),
        )
        self.assertEqual(
            job["output"]["tasks"],
            [
                {
                    "title": "Send the checklist",
                    "due": "Friday",
                    "owner": "self",
                    "source_ids": ["fenwick-call"],
                }
            ],
        )

    def test_pdf_cross_reference_points_to_valid_objects_across_pages(self):
        body = "# White paper\n\n" + "  \n".join(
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

    def test_pdf_keeps_wrapped_headings_and_subheadings_with_cited_content(self):
        intro = "  \n".join(f"Result row {i:02d}" for i in range(40))
        heading = (
            "Recommendations for confirming the measurement procedure "
            "across participating locations"
        )
        body = (
            f"# Review\n\n{intro}\n\n## {heading}\n\n"
            "### Eligibility\n\nThe review remains open. [[fenwick-deal]]"
        )
        _, _, pdf = export_artifact(draft("white_paper", body=body), "pdf")
        page_text = [
            [
                bytes.fromhex(value.decode()).decode("cp1252")
                for value in re.findall(rb"<([\da-f]*)> Tj", stream)
            ]
            for stream in re.findall(rb"\nstream\n(.*?)endstream", pdf, re.DOTALL)
        ]
        self.assertEqual(len(page_text), 2)
        self.assertEqual([line for line in page_text[0] if line][-1], "Result row 39")
        self.assertEqual(
            [line for line in page_text[1] if line][:4],
            [
                "Recommendations for confirming the measurement procedure across",
                "participating locations",
                "Eligibility",
                "The review remains open. [1]",
            ],
        )
        self.assertIn(b"/Count 2 /Kids [ 5 0 R 7 0 R ]", pdf)
        self.assertTrue(all(f"Result row {i:02d}" in page_text[0] for i in range(40)))

    def test_empty_and_unsupported_exports_fail_locally(self):
        job = draft("email")
        with self.assertRaisesRegex(ValueError, "format is unavailable"):
            export_artifact(job, "pptx")
        with self.assertRaisesRegex(ValueError, "no content"):
            export_artifact({**job, "body": " "}, "md")


if __name__ == "__main__":
    unittest.main()
