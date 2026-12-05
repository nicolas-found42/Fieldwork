import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from desk import Desk
from golden_eval import Snapshot
from travel import _entry_view, parse_confirmation
from vault import Vault

FLIGHT = """Flight: FW 231
Confirmation: FICTIONAL23
From: San Francisco (SFO)
To: Tokyo (HND)
Departure: 2026-12-05 23:45 America/Los_Angeles
Arrival: 12/07/2026 05:50 Asia/Tokyo
"""
HOTEL = """Hotel: Harbor Hotel
Address: 7 Wharf Road
Confirmation: HOTEL07
Check-in: 2026-12-07 3:30 PM Asia/Tokyo
Check-out: 2026-12-10 10:00 Asia/Tokyo
Check-in instructions: Bring the booking reference to the front desk.
"""


def load_mail(desk, body=FLIGHT):
    snapshot = Snapshot(
        "Gmail",
        [
            {
                "source": "Gmail",
                "source_id": "fictional-flight",
                "title": "FW 231 confirmation",
                "body": body,
                "folder": "email",
                "classification": "travel_confirmation",
                "modified_at": "2026-12-05T14:00:00Z",
            }
        ],
    )
    desk.vault = Vault(desk.vault.root, adapters=[snapshot], include_fixtures=False)
    with desk.tx(write=True) as db:
        db.execute("delete from vault_sync")
        desk.vault.sync(db, {}, online=True)
        return next(
            row["id"] for row in desk.vault.evidence(db) if row["source"] == "Gmail"
        )


class TravelTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.desk = Desk(self.root, mode="workspace")
        self.source = load_mail(self.desk)
        self.id = self.desk.travel_action(
            {"action": "save_trip", "data": {"title": "Tokyo visit"}}
        )["id"]

    def current(self):
        return self.desk.travel_records(self.id)

    def act(self, action, **fields):
        return self.desk.travel_action(
            {
                "action": action,
                "id": self.id,
                "revision": self.current()["revision"],
                **fields,
            }
        )

    def attach(self, name, body):
        self.desk.attach_travel(self.id, self.current()["revision"], name, body)

    def editable(self):
        current = self.current()
        return {
            "title": current["title"],
            "entries": [
                {
                    "id": row["id"],
                    "fields": {
                        key: value["value"] for key, value in row["fields"].items()
                    },
                }
                for row in current["entries"]
            ],
        }

    def test_overnight_trip_keeps_edited_dates_zones_and_originals_offline(self):
        self.act("attach_trip_source", source=self.source)
        self.attach("hotel.txt", HOTEL.encode())
        self.attach("photo.heic", b"opaque document bytes")
        current = self.current()
        self.assertEqual(self.desk.state()["accounts"], {})
        self.assertFalse(self.desk.state()["online"])
        with self.desk.tx() as db:
            self.assertTrue(
                all(
                    record["id"] != self.source
                    for record in self.desk.vault.search_evidence(db, None, "draft")
                )
            )
        self.assertEqual(len(current["entries"]), 2)
        flight, hotel = current["entries"]
        self.assertEqual(flight["fields"]["departure_date"]["value"], "2026-12-05")
        self.assertEqual(
            flight["fields"]["departure_zone"]["value"], "America/Los_Angeles"
        )
        self.assertEqual(flight["fields"]["arrival_time"]["value"], "05:50")
        self.assertEqual(flight["fields"]["arrival_date"]["value"], "")
        self.assertEqual(
            flight["fields"]["arrival_date"]["candidates"][0]["raw"], "12/07/2026"
        )
        self.assertEqual(hotel["fields"]["checkin_time"]["value"], "15:30")
        self.assertEqual(hotel["fields"]["checkin_zone"]["value"], "Asia/Tokyo")
        fields = self.editable()
        fields["entries"][0]["fields"]["arrival_date"] = "2026-12-07"
        self.act("save_trip", data=fields)
        self.act("prepare_trip")
        self.desk = Desk(self.root, mode="workspace")
        load_mail(self.desk)
        ready = self.current()
        self.assertTrue(ready["ready"])
        self.assertTrue(ready["checked"])
        flight, _ = ready["entries"]
        self.assertEqual(flight["fields"]["arrival_date"]["origin"], "user")
        self.assertEqual(
            flight["fields"]["arrival_date"]["candidates"][0]["raw"], "12/07/2026"
        )
        self.assertEqual(flight["fields"]["departure_date"]["value"], "2026-12-05")
        self.assertEqual(flight["warnings"], {})
        self.assertTrue(all(row["captured"] for row in ready["sources"]))
        self.assertIn("Bring the booking reference", ready["arrival"])
        output, name, media_type = self.desk.travel_export(self.id, ready["revision"])
        self.assertEqual((name, media_type), ("travel-pack.zip", "application/zip"))
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            manifest = json.loads(archive.read("itinerary.json"))
            self.assertTrue(manifest["ready"])
            documents = manifest["document_paths"]
            self.assertEqual(archive.read(documents[self.source]).decode(), FLIGHT)
            self.assertEqual(
                archive.read(documents[ready["sources"][1]["id"]]), HOTEL.encode()
            )
            self.assertEqual(
                archive.read(documents[ready["sources"][2]["id"]]),
                b"opaque document bytes",
            )
            self.assertIn("7 Wharf Road", archive.read("arrival-brief.txt").decode())
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_updated_or_unavailable_sources_are_not_live_confirmations(self):
        self.act("attach_trip_source", source=self.source)
        self.act("prepare_trip")
        load_mail(self.desk, FLIGHT.replace("05:50", "07:20"))
        self.act("check_trip")
        self.assertEqual(self.current()["sources"][0]["availability"], "updated")
        self.assertEqual(
            self.current()["entries"][0]["fields"]["arrival_time"]["value"], "05:50"
        )
        with self.desk.tx(write=True) as db:
            self.desk.vault.configure_policy(db, [], None)
        latest = self.current()
        self.assertFalse(latest["ready"])
        self.assertNotIn("body", latest["sources"][0])
        self.assertEqual(latest["entries"][0]["fields"]["departure_date"]["value"], "")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.act("prepare_trip")
        output = self.desk.travel_export(self.id, latest["revision"])[0]
        with zipfile.ZipFile(io.BytesIO(output)) as archive:
            self.assertEqual(
                archive.namelist(), ["arrival-brief.txt", "itinerary.json"]
            )
            self.assertFalse(json.loads(archive.read("itinerary.json"))["ready"])

    def test_date_zone_and_daylight_saving_conflicts_remain_visible(self):
        source = {
            "id": "test",
            "title": "Test booking",
            "body": "Flight: VX 50\nDeparture: 2026-11-01T01:15 America/New_York\n"
            "Arrival: 2026-11-01 06:45 CST\nDeparture date: unclear",
        }
        [flight] = parse_confirmation(source)
        self.assertEqual(flight["fields"]["departure_date"]["value"], "")
        self.assertEqual(flight["fields"]["arrival_zone"]["value"], "")
        self.assertEqual(
            flight["fields"]["arrival_zone"]["candidates"][0]["raw"], "CST"
        )
        source["body"] = source["body"].split("\nDeparture date:")[0]
        [flight] = parse_confirmation(source)
        warnings = _entry_view(flight, set())["warnings"]
        self.assertIn("ambiguous at a zone transition", warnings["departure"])
        self.assertIn("zone unresolved", warnings["arrival"])

    def test_legacy_paperwork_attachments_survive_the_shared_file_store(self):
        packet = self.desk.paperwork_action(
            {
                "action": "save_paperwork",
                "data": {
                    "title": "Receipt sample",
                    "template": "reimbursement-v1",
                    "claimant": "Local claimant",
                },
            }
        )["id"]
        content = b"Vendor: Pine Inn\nTotal: USD 24.50"
        result = self.desk.attach_paperwork(packet, 1, "receipt.txt", content)
        receipt = self.desk.paperwork_records(packet)["lines"][0]
        with self.desk.tx(write=True) as db:
            db.execute("alter table original_documents rename to paperwork_files")
        reopened = Desk(self.root, mode="workspace")
        self.assertEqual(
            reopened.paperwork_export(packet, result["revision"], receipt["id"])[0],
            content,
        )
