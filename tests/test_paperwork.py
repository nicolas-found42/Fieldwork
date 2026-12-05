import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from desk import Desk

PINE = b"Vendor: Pine Inn\nDate: 2026-12-05\nTotal: USD 24.50\n"
OAK = "Merchant: Oak Café\nDate: smudged\nTotal: $15.00 USD\n".encode()


class PaperworkTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.identity = self.desk.paperwork_action(
            {
                "action": "save_paperwork",
                "data": {
                    "title": "Site visit",
                    "template": "reimbursement-v1",
                    "claimant": "Nora Reed",
                },
            }
        )["id"]

    def current(self, revision=None):
        return self.desk.paperwork_records(self.identity, revision=revision)

    def attach(self, name, body):
        return self.desk.attach_paperwork(
            self.identity, self.current()["revision"], name, body
        )

    def editable(self):
        packet = self.current()
        return {
            "title": packet["title"],
            "template": packet["template"],
            "claimant": packet["claimant"],
            "mixed_reviewed": packet["mixed_reviewed"],
            "lines": [
                {
                    "id": row["id"],
                    "included": row["included"],
                    "keep_duplicate": row["keep_duplicate"],
                    "fields": {
                        key: field["value"] for key, field in row["fields"].items()
                    },
                }
                for row in packet["lines"]
            ],
        }

    def save(self, fields, action="save_paperwork"):
        return self.desk.paperwork_action(
            {
                "action": action,
                "id": self.identity,
                "revision": self.current()["revision"],
                "data": fields,
            }
        )

    def archive(self, revision=None):
        content, name, kind = self.desk.paperwork_export(
            self.identity, revision or self.current()["revision"]
        )
        self.assertEqual((name, kind), ("reimbursement.zip", "application/zip"))
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.addCleanup(archive.close)
        return archive, json.loads(archive.read("packet.json"))

    def test_reimbursement_writes_exact_attributed_totals_and_original_receipts(self):
        self.attach("pine.txt", PINE)
        uploaded = self.attach("oak.txt", OAK)
        draft = self.current()
        self.assertEqual(self.desk.state()["accounts"], {})
        self.assertFalse(self.desk.state()["online"])
        self.assertEqual(draft["checks"]["totals"], {"USD": "39.50"})
        self.assertEqual(draft["checks"]["status"], "Draft packet")
        self.assertEqual(draft["lines"][1]["fields"]["date"]["value"], "")
        self.assertEqual(draft["lines"][0]["fields"]["amount"]["origin"], "receipt")
        self.assertEqual(
            draft["lines"][0]["fields"]["amount"]["candidates"][0]["excerpt"],
            "Total: USD 24.50",
        )
        archive, manifest = self.archive()
        self.assertIn(b"Unresolved checks", archive.read("reimbursement.html"))
        self.assertIn(b"Receipt date", archive.read("reimbursement.html"))
        self.assertEqual(manifest["checks"]["status"], "Draft packet")
        with self.assertRaisesRegex(ValueError, "Resolve"):
            self.save(self.editable(), "review_paperwork")

        edited = self.editable()
        edited["lines"][0]["fields"]["vendor"] = "Pine Inn Annex"
        edited["lines"][0]["fields"]["purpose"] = "Lodging for the site visit"
        edited["lines"][1]["fields"].update(
            date="2026-12-05", purpose="Meal during the site visit"
        )
        self.save(edited, "review_paperwork")
        self.desk = Desk(self.root, mode="workspace")
        reopened = self.current()
        self.assertEqual(reopened["checks"]["status"], "Reviewed packet")
        self.assertEqual(reopened["checks"]["blockers"], [])
        self.assertEqual(reopened["checks"]["totals"], {"USD": "39.50"})
        self.assertEqual(reopened["lines"][1]["fields"]["date"]["origin"], "user")
        old_vendor = reopened["lines"][0]["fields"]["vendor"]
        self.assertEqual(old_vendor["origin"], "user")
        self.assertEqual(old_vendor["candidates"][0]["value"], "Pine Inn")
        archive, manifest = self.archive()
        self.assertEqual(archive.read("receipts/01-pine.txt"), PINE)
        self.assertEqual(archive.read("receipts/02-oak.txt"), OAK)
        self.assertIn(b"USD 39.50", archive.read("reimbursement.html"))
        self.assertIn(b"Reviewed packet", archive.read("reimbursement.html"))
        self.assertEqual(manifest["lines"], reopened["lines"])
        self.assertEqual(
            self.current(uploaded["revision"])["lines"][1]["fields"]["date"]["value"],
            "",
        )
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_duplicates_and_mixed_currencies_require_explicit_review(self):
        self.attach("pine.txt", PINE)
        self.attach("another-pine.txt", PINE)
        self.attach("rail.txt", b"Vendor: Rail\nDate: 2026-12-04\nTotal: EUR 9.50")
        self.attach("photo.heic", b"fictional opaque photo bytes")
        packet = self.current()
        self.assertEqual(packet["checks"]["totals"], {"EUR": "9.50", "USD": "24.50"})
        duplicate = packet["checks"]["expenses"][1]
        self.assertEqual(duplicate["duplicate"], packet["lines"][0]["id"])
        self.assertFalse(duplicate["counted"])
        self.assertIn("attachment only", packet["lines"][3]["extraction_issue"])
        self.assertIn(
            "Review the separate currency totals.", packet["checks"]["blockers"]
        )
        edited = self.editable()
        edited["lines"][0]["fields"]["purpose"] = "Site visit"
        edited["lines"][1]["included"] = False
        edited["lines"][2]["fields"]["purpose"] = "Train to site"
        edited["lines"][3]["included"] = False
        self.save(edited)
        with self.assertRaisesRegex(ValueError, "Resolve"):
            self.save(edited, "review_paperwork")
        edited["mixed_reviewed"] = True
        self.save(edited, "review_paperwork")
        prior = self.current()
        attachment = prior["lines"][3]["id"]
        self.desk.paperwork_action(
            {
                "action": "remove_paperwork_attachment",
                "id": self.identity,
                "revision": prior["revision"],
                "attachment": attachment,
            }
        )
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.desk.paperwork_export(
                self.identity, self.current()["revision"], attachment
            )
        self.assertEqual(
            self.desk.paperwork_export(self.identity, prior["revision"], attachment)[0],
            b"fictional opaque photo bytes",
        )

    def test_unreadable_receipt_and_conflicting_amounts_can_be_manually_completed(self):
        self.attach("unreadable.pdf", b"damaged file with a PDF extension")
        self.attach(
            "conflict.txt",
            b"Vendor: Gallery\nDate: 12/10/2026\nCurrency: EUR\nTotal: USD 20.00\nGrand total: 24.50",
        )
        packet = self.current()
        self.assertIn("manually", packet["lines"][0]["extraction_issue"])
        conflict = packet["lines"][1]["fields"]
        self.assertEqual(
            {row["value"] for row in conflict["amount"]["candidates"]},
            {"20.00", "24.50"},
        )
        self.assertEqual(
            {row["value"] for row in conflict["currency"]["candidates"]}, {"EUR", "USD"}
        )
        self.assertEqual(
            [conflict[key]["value"] for key in ("amount", "date", "currency")],
            ["", "", ""],
        )
        edited = self.editable()
        edited["lines"][0]["fields"] = {
            "vendor": "Café",
            "date": "2026-12-05",
            "currency": "USD",
            "amount": "18",
            "tax": "",
            "purpose": "Team meal",
        }
        edited["lines"][1]["included"] = False
        self.save(edited, "review_paperwork")
        reopened = self.current()
        self.assertEqual(reopened["checks"]["totals"], {"USD": "18.00"})
        self.assertEqual(reopened["lines"][0]["fields"]["amount"]["origin"], "user")
        self.assertEqual(reopened["lines"][0]["fields"]["tax"]["value"], "")
