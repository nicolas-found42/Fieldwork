import base64
import io
import json
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from test_workspace_storage import isolated_keychain

from cloud_conversation_sources import FIREFLIES, SLACK
from cloud_google_sources import CALENDAR, GMAIL, office_text
from cloud_http import ProviderError, _mcp_response
from cloud_sources import DRAGON_URL, GOOGLE_SCOPE, GOOGLE_TOKEN, CloudConnections
from cloud_work_sources import ASANA, HUBSPOT, NOTION
from vault import Vault


class MemoryKeychain:
    def __init__(self):
        self.values = {}
        self.fail = False

    def set(self, account, value):
        if self.fail:
            raise ValueError("Synthetic Keychain write failure.")
        self.values[account] = value

    def get(self, account):
        return self.values.get(account)

    def delete(self, account):
        self.values.pop(account, None)


def gmail_message(
    identity, title, body, from_="Morgan Reed <morgan@acme.test>", **more
):
    return {
        "id": identity,
        "internalDate": "1782777600000",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "Subject", "value": title},
                {"name": "From", "value": from_},
                {"name": "To", "value": "Taylor <taylor@example.test>"},
                *({"name": key, "value": value} for key, value in more.items()),
            ],
            "parts": [
                {
                    "mimeType": "text/html",
                    "body": {"data": mail_bytes(f"<p>{body} in HTML</p>")},
                },
                {"mimeType": "text/plain", "body": {"data": mail_bytes(body)}},
            ],
        },
    }


def mail_bytes(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def office_archive(parts):
    mem = io.BytesIO()
    with zipfile.ZipFile(mem, "w") as package:
        for path, data in parts.items():
            package.writestr(path, data)
    return mem.getvalue()


class CloudSourceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.store = MemoryKeychain()

    def connection(self, source, simulated_http, **options):
        cloud = CloudConnections(
            self.directory, keychain=self.store, http=simulated_http
        )
        cloud.configure(source, {"token": "fixture-bearer", **options})
        return cloud, cloud.adapters()[cloud.options(source)["name"]]

    def test_unsigned_configuration_and_atomic_account_switch(self):
        cloud = CloudConnections(self.directory, keychain=self.store)
        self.assertEqual(len(cloud.list()), 10)
        self.assertEqual(cloud.options("gmail")["status"], "disconnected")
        placeholder = cloud.configure("gmail")
        self.assertEqual(placeholder["status"], "setup required")
        self.assertFalse(self.store.values)
        first = cloud.configure("gmail", {"token": "first-token"})
        self.assertEqual(cloud.token("gmail"), "first-token")
        self.assertNotIn("first-token", cloud.path.read_text())
        self.assertNotIn("first-token", json.dumps(cloud.list()))
        self.assertNotIn("credential_slot", first)
        self.store.fail = True
        with self.assertRaisesRegex(ValueError, "Keychain write failure"):
            cloud.configure("gmail", {"token": "failed-write"})
        self.assertEqual(cloud.token("gmail"), "first-token")
        self.assertEqual(
            cloud.options("gmail")["connection_id"], first["connection_id"]
        )
        self.store.fail = False
        second = cloud.configure("gmail", {"token": "second-token"})
        self.assertNotEqual(first["connection_id"], second["connection_id"])
        self.assertEqual(cloud.token("Gmail"), "second-token")
        self.assertEqual(len(self.store.values), 1)
        cloud.disconnect("gmail")
        self.assertFalse(self.store.values)
        self.assertIsNone(cloud.adapters()["Gmail"].epoch())

    def test_setup_links_point_at_the_provider_credential_pages(self):
        cloud = CloudConnections(self.directory, keychain=self.store)
        for item in cloud.list():
            if item["key"] == "folders":
                self.assertEqual(item["setup_links"], [])
                self.assertEqual(item["setup_hint"], "")
                continue
            self.assertTrue(item["setup_links"], item["key"])
            self.assertTrue(item["setup_hint"], item["key"])
            for label, url in item["setup_links"]:
                self.assertTrue(label, item["key"])
                self.assertTrue(url.startswith("https://"), item["key"])
            self.assertIn(item["setup_url"], [url for _, url in item["setup_links"]])

    def test_folder_configuration_accepts_paths_with_spaces_and_no_credentials(self):
        cloud = CloudConnections(self.directory / "app", keychain=self.store)
        watched = self.directory / "Deal docs"
        watched.mkdir()
        (watched / "plan.md").write_text("# Customer plan\n\nReach Morgan in June.")
        folder = cloud.configure("Local folders", {"paths": str(watched)})
        self.assertEqual(folder["paths"], [str(watched.resolve())])
        self.assertFalse(self.store.values)
        adapter = cloud.adapters()["Local folders"]
        self.assertTrue(adapter.offline)
        [record] = adapter.pull({}, {}).changes
        self.assertEqual(record["title"], "Customer plan")
        self.assertIn("Reach Morgan in June.", record["body"])

    def test_oauth_pkce_refresh_and_gmail_send_permission(self):
        callback = "http://127.0.0.1:8741/connection/callback/gmail"
        scopes = GOOGLE_SCOPE + "gmail.readonly " + GOOGLE_SCOPE + "gmail.compose"
        calls = []

        def http(url, **kwargs):
            self.assertEqual(url, GOOGLE_TOKEN)
            form = kwargs["form"]
            calls.append(form)
            self.assertEqual(form["client_secret"], "synthetic-client-secret")
            if form["grant_type"] == "authorization_code":
                self.assertEqual(form["code"], "synthetic-code")
                self.assertEqual(form["redirect_uri"], callback)
                self.assertGreater(len(form["code_verifier"]), 43)
                return {
                    "scope": scopes,
                    "refresh_token": "synthetic-refresh",
                    "access_token": "synthetic-initial",
                    "expires_in": 1,
                }
            self.assertEqual(form["refresh_token"], "synthetic-refresh")
            return {"access_token": "synthetic-refreshed", "expires_in": 3600}

        cloud = CloudConnections(self.directory, keychain=self.store, http=http)
        cloud.configure(
            "gmail",
            {
                "client_id": "desktop",
                "client_secret": "synthetic-client-secret",
                "allow_write": True,
            },
        )
        with self.assertRaisesRegex(ValueError, "loopback"):
            cloud.authorization_url("gmail", "http://external.test:8080/callback")
        query = parse_qs(urlsplit(cloud.authorization_url("gmail", callback)).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["scope"], [scopes])
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            cloud.complete_authorization(
                "gmail", callback, "synthetic-code", "bad-state"
            )
        self.assertEqual(calls, [])
        connected = cloud.complete_authorization(
            "gmail", callback, "synthetic-code", query["state"][0]
        )
        self.assertEqual(connected["status"], "connected")
        with self.assertRaisesRegex(ValueError, "could not be verified"):
            cloud.complete_authorization(
                "gmail", callback, "synthetic-code", query["state"][0]
            )
        self.assertEqual(cloud.token("gmail", "draft"), "synthetic-refreshed")
        self.assertEqual(cloud.token("gmail"), "synthetic-refreshed")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            connected["connection_id"], cloud.options("gmail")["connection_id"]
        )
        with self.assertRaisesRegex(ValueError, "Enable Gmail send"):
            cloud.token("gmail", "send")
        cloud.configure("gmail", {"allow_send": True})
        with self.assertRaisesRegex(ValueError, "grant the required"):
            cloud.token("gmail", "send")
        cloud.forget_credentials()
        self.assertEqual(cloud.options("gmail")["status"], "setup required")
        self.assertFalse(self.store.values)
        self.assertNotIn("synthetic-client-secret", cloud.path.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "Uses an isolated macOS Keychain")
    def test_real_keychain_keeps_workspace_tokens_separate(self):
        with isolated_keychain(self.directory / "source-test.keychain") as isolated:
            one = CloudConnections(self.directory / "one", keychain=isolated)
            two = CloudConnections(self.directory / "two", keychain=isolated)
            one.configure("hubspot", {"token": "workspace-one"})
            two.configure("hubspot", {"token": "workspace-two"})
            one.configure("hubspot", {"token": "workspace-one-rotated"})
            self.assertEqual(one.token("hubspot"), "workspace-one-rotated")
            self.assertEqual(two.token("hubspot"), "workspace-two")
            one.forget_credentials()
            self.assertEqual(two.token("hubspot"), "workspace-two")
            with self.assertRaisesRegex(ValueError, "Connect this provider"):
                one.token("hubspot")

    def test_gmail_backfill_checkpoint_incremental_deletion_and_epoch(self):
        calls = []
        stage = {"new_token": False, "delta": False}

        def http(url, **kwargs):
            query = kwargs.get("query", {})
            calls.append((url, dict(query)))
            if url == GMAIL + "/profile":
                return {"emailAddress": "taylor@example.test", "historyId": "350"}
            if url == GMAIL + "/threads":
                if stage["new_token"]:
                    return {"threads": [{"id": "a"}]}
                if query.get("pageToken") == "next":
                    return {"threads": [{"id": "newsletter"}]}
                return {"threads": [{"id": "a"}], "nextPageToken": "next"}
            if url == GMAIL + "/history":
                self.assertEqual(query.get("startHistoryId"), "350")
                if query.get("pageToken") == "history-2":
                    return {"historyId": "360", "history": []}
                return {
                    "historyId": "360",
                    "nextPageToken": "history-2",
                    "history": [{"messagesDeleted": [{"message": {"threadId": "a"}}]}],
                }
            if url.endswith("/newsletter"):
                return {
                    "messages": [
                        gmail_message(
                            "news",
                            "Release bulletin",
                            "Spring offers",
                            **{"List-Unsubscribe": "<mailto:leave@acme.test>"},
                        )
                    ],
                }
            if stage["delta"]:
                raise ProviderError("Thread is gone", 404)
            return {
                "messages": [
                    gmail_message("1", "Proposed handoff", "Send the test plan.")
                ]
            }

        cloud, gmail = self.connection("gmail", http)
        first = gmail.pull({}, {})
        [mail] = first.changes
        self.assertIn("Send the test plan.", mail["body"])
        self.assertNotIn("in HTML", mail["body"])
        self.assertEqual(mail["email"], "morgan@acme.test")
        self.assertEqual(mail["domain"], "acme.test")
        self.assertEqual(first.cursor["state"]["gmail_backfill"]["next"], "next")

        # A new process resumes the list page using the stored Gmail cursor.
        cloud = CloudConnections(self.directory, keychain=self.store, http=http)
        gmail = cloud.adapters()["Gmail"]
        second = gmail.pull({}, first.cursor)
        self.assertEqual(second.changes, [])
        self.assertEqual(second.cursor["state"]["history"], "350")
        self.assertIn(
            (GMAIL + "/threads", {"maxResults": 50, "pageToken": "next"}), calls
        )
        stage["delta"] = True
        delta = gmail.pull({}, second.cursor)
        self.assertTrue(gmail.catching_up(delta.cursor))
        self.assertEqual(delta.cursor["state"]["history"], "350")
        self.assertEqual(
            delta.changes,
            [
                {
                    "source": "Gmail",
                    "source_id": "a",
                    "deleted": True,
                    "source_connection_id": first.cursor["epoch"],
                }
            ],
        )
        final = gmail.pull({}, json.loads(json.dumps(delta.cursor)))
        self.assertFalse(gmail.catching_up(final.cursor))
        self.assertEqual(final.cursor["state"]["history"], "360")
        self.assertEqual(final.changes, [])

        stage.update(new_token=True, delta=False)
        cloud.configure("gmail", {"token": "replacement-token"})
        switched = gmail.pull({}, second.cursor)
        self.assertNotEqual(switched.cursor["epoch"], second.cursor["epoch"])
        self.assertEqual([row["source_id"] for row in switched.changes], ["a", "a"])
        self.assertTrue(switched.changes[0]["deleted"])
        self.assertEqual(
            switched.changes[0]["source_connection_id"], second.cursor["epoch"]
        )
        self.assertEqual(
            switched.changes[1]["source_connection_id"], switched.cursor["epoch"]
        )

    def test_gmail_travel_backfill_keeps_bookings_and_excludes_other_automation(self):
        queried = []

        def http(url, **kwargs):
            query = kwargs.get("query", {})
            if url == GMAIL + "/profile":
                return {"emailAddress": "taylor@example.test", "historyId": "350"}
            if url == GMAIL + "/history":
                return {"historyId": "350", "history": []}
            if url == GMAIL + "/threads":
                if "q" not in query:
                    return {"threads": []}
                queried.append(query)
                return {"threads": [{"id": "hotel"}, {"id": "billing"}]}
            if url.endswith("/hotel"):
                return {"messages": [gmail_message(
                    "hotel", "Hotel booking confirmation", "Hotel: Harbor Hotel\nCheck-in: 2026-12-07 15:00 Asia/Tokyo",
                    **{"Auto-Submitted": "auto-generated"},
                )]}
            if url.endswith("/billing"):
                return {"messages": [gmail_message(
                    "billing", "Payment confirmation", "A utility payment posted.",
                    **{"Auto-Submitted": "auto-generated"},
                )]}
            self.fail(url)

        _, gmail = self.connection("gmail", http)
        initial = gmail.pull({}, {})
        initial.cursor["state"].pop("travel_confirmations")
        migrated = gmail.pull({}, initial.cursor)
        self.assertEqual(len(queried), 1)
        self.assertIn("subject:confirmation", queried[0]["q"])
        [hotel] = migrated.changes
        self.assertEqual(hotel["classification"], "travel_confirmation")
        self.assertIn("Harbor Hotel", hotel["body"])
        self.assertFalse(hotel.get("participants"))
        self.assertEqual(gmail.pull({}, migrated.cursor).changes, [])
        self.assertEqual(len(queried), 1)

    def test_calendar_uses_sync_token_and_refreshes_invalid_cursor(self):
        rounds = []
        event = {
            "id": "customer-review",
            "summary": "Customer review",
            "start": {"dateTime": "2026-07-02T11:00:00Z"},
            "attendees": [{"displayName": "Morgan", "email": "morgan@acme.test"}],
            "updated": "2026-06-30T16:00:00Z",
        }

        def http(url, **kwargs):
            self.assertEqual(url, CALENDAR + "/calendars/primary/events")
            query = dict(kwargs["query"])
            if query.get("fields") == "nextPageToken,items(id)":
                return {"items": [{"id": "customer-review"}]}
            rounds.append(query)
            if query.get("syncToken") == "c1":
                raise ProviderError("Expired cursor", 410)
            if len(rounds) == 1:
                return {"items": [event], "nextSyncToken": "c1"}
            if "pageToken" not in query:
                return {
                    "items": [{**event, "id": "partner-briefing"}],
                    "nextPageToken": "page-2",
                }
            self.assertEqual(query["pageToken"], "page-2")
            return {"items": [], "nextSyncToken": "c2"}

        _, calendar = self.connection("calendar", http, calendar_ids="primary")
        initial = calendar.pull({}, {})
        [meeting] = initial.changes
        self.assertEqual(meeting["source_id"], "primary/customer-review")
        self.assertIn("2026-07-02T11:00:00Z", meeting["body"])
        delta = calendar.pull({}, initial.cursor)
        self.assertEqual(len(rounds), 3)
        self.assertNotIn("syncToken", rounds[-1])
        self.assertTrue(calendar.catching_up(delta.cursor))
        self.assertEqual(
            set(delta.cursor["inventory"]),
            {"primary/customer-review", "primary/partner-briefing"},
        )
        final = calendar.pull({}, json.loads(json.dumps(delta.cursor)))
        self.assertEqual(final.cursor["state"]["calendars"], {"primary": "c2"})
        self.assertEqual(
            [(row["source_id"], row["deleted"]) for row in final.changes],
            [("primary/customer-review", True)],
        )
        self.assertFalse(calendar.catching_up(final.cursor))

    def test_drive_folder_changes_and_multiple_sheet_export(self):
        xlsx = office_archive(
            {
                "xl/workbook.xml": '<workbook><sheets><sheet name="Prospects"/><sheet name="Deals"/></sheets></workbook>',
                "xl/sharedStrings.xml": "<sst><si><t>Northwind</t></si></sst>",
                "xl/worksheets/sheet1.xml": '<sheet><row><c r="A1" t="s"><v>0</v></c></row></sheet>',
                "xl/worksheets/sheet2.xml": '<sheet><row><c r="B3"><v>21</v></c></row></sheet>',
            }
        )
        provider_files = [
            {
                "id": "sheet",
                "name": "Accounts",
                "parents": ["chosen-folder"],
                "mimeType": "application/vnd.google-apps.spreadsheet",
            },
            {
                "id": "doc",
                "name": "Overview",
                "parents": ["chosen-folder"],
                "mimeType": "application/vnd.google-apps.document",
            },
        ]

        def http(url, **kwargs):
            query = kwargs.get("query", {})
            if url.endswith("/files/chosen-folder"):
                return {"mimeType": "application/vnd.google-apps.folder"}
            if url.endswith("/files"):
                return {"files": provider_files}
            if url.endswith("/files/sheet/export"):
                self.assertTrue(query["mimeType"].endswith(".sheet"))
                self.assertEqual(kwargs["timeout"], 60)
                return xlsx
            if url.endswith("/files/doc/export"):
                self.assertEqual(query["mimeType"], "text/plain")
                return b"Account terms"
            self.fail(url)

        _, drive = self.connection("drive", http, source_folder_ids="chosen-folder")
        progress = []
        initial = drive.pull_with_progress(
            {}, {}, lambda **update: progress.append(update)
        )
        self.assertEqual(
            [entry["backfill"]["checked"] for entry in progress if "backfill" in entry],
            [0, 1, 2],
        )
        files = {row["source_id"]: row for row in initial.changes}
        self.assertIn("Prospects\nA1: Northwind", files["sheet"]["body"])
        self.assertIn("Deals\nB3: 21", files["sheet"]["body"])
        provider_files.pop(0)
        delta = drive.pull({}, initial.cursor)
        self.assertEqual([row["source_id"] for row in delta.changes], ["sheet"])
        self.assertTrue(delta.changes[0]["deleted"])

    def test_drive_presentation_uses_declared_order_and_note_relationships(self):
        presentation = '<p xmlns:r="urn:relationships"><sldIdLst><sldId r:id="B"/><sldId r:id="A"/></sldIdLst></p>'
        ordered = (
            '<Relationships><Relationship Id="A" Type="http://fixture/slide" Target="slides/slide1.xml"/>'
            '<Relationship Id="B" Type="http://fixture/slide" Target="slides/slide2.xml"/></Relationships>'
        )
        notes = (
            '<Relationships><Relationship Id="N" Type="http://fixture/notesSlide" '
            'Target="../notesSlides/notesSlide7.xml"/></Relationships>'
        )
        deck = office_archive(
            {
                "ppt/presentation.xml": presentation,
                "ppt/_rels/presentation.xml.rels": ordered,
                "ppt/slides/slide1.xml": "<slide><t>Follow-up</t></slide>",
                "ppt/slides/slide2.xml": "<slide><t>Kickoff</t></slide>",
                "ppt/slides/_rels/slide2.xml.rels": notes,
                "ppt/notesSlides/notesSlide7.xml": "<notes><t>Introduce the account lead.</t></notes>",
            }
        )
        self.assertEqual(
            office_text(deck, "ppt"),
            "Slide 1\nKickoff\n\nNotes for slide 1\nIntroduce the account lead.\n\nSlide 2\nFollow-up",
        )

    def test_drive_choice_is_required_and_progress_spans_folders_and_batches(self):
        exports = []
        folder_mime = "application/vnd.google-apps.folder"

        def file(identity, parent):
            return {
                "id": identity,
                "name": identity,
                "parents": [parent],
                "mimeType": "application/vnd.google-apps.document",
                "version": "1",
            }

        def http(url, **kwargs):
            query = kwargs.get("query", {})
            if url.endswith("/files/chosen-folder"):
                return {"mimeType": folder_mime, "driveId": "shared-drive"}
            if url.endswith("/files"):
                self.assertEqual(query["driveId"], "shared-drive")
                self.assertEqual(query["corpora"], "drive")
                if "'chosen-folder' in parents" in query["q"]:
                    if query.get("pageToken"):
                        self.assertEqual(query["pageToken"], "next")
                        return {
                            "files": [
                                file("root-doc", "chosen-folder"),
                                file("outside", "another-folder"),
                            ]
                        }
                    return {
                        "files": [
                            {
                                "id": "nested",
                                "mimeType": folder_mime,
                                "parents": ["chosen-folder"],
                            },
                            {
                                "id": "shortcut",
                                "mimeType": "application/vnd.google-apps.shortcut",
                                "parents": ["chosen-folder"],
                            },
                        ],
                        "nextPageToken": "next",
                    }
                self.assertIn("'nested' in parents", query["q"])
                return {"files": [file(f"nested-{i:02d}", "nested") for i in range(14)]}
            if url.endswith("/export"):
                exports.append(url.split("/")[-2])
                return b"Scoped Drive fixture"
            self.fail(url)

        cloud, drive = self.connection("drive", http)
        self.assertEqual(drive.status(), "setup required")
        self.assertEqual(drive.pull({}, {}).changes, [])
        self.assertFalse(drive.catching_up({}))
        with self.assertRaisesRegex(ValueError, "specific Google Drive folder"):
            cloud.configure("drive", {"source_folder_ids": "root"})
        options = cloud.configure(
            "drive",
            {
                "source_folder_ids": "https://drive.google.com/drive/u/0/folders/chosen-folder?usp=sharing\nchosen-folder"
            },
        )
        self.assertEqual(options["source_folder_ids"], "chosen-folder")
        first = drive.pull({}, {})
        self.assertEqual(len(first.changes), 10)
        self.assertEqual(
            first.cursor["backfill_progress"],
            {"checked": 10, "total": 15, "unit": "files"},
        )
        restarted = cloud.adapters()["Google Drive"]
        second = restarted.pull({}, json.loads(json.dumps(first.cursor)))
        self.assertEqual(len(second.changes), 5)
        self.assertFalse(restarted.catching_up(second.cursor))
        self.assertEqual(len(exports), 15)
        self.assertNotIn("outside", exports)
        self.assertNotIn("shortcut", exports)
        self.assertEqual(restarted.pull({}, second.cursor).changes, [])
        self.assertEqual(len(exports), 15)

    def test_source_backoff_keeps_cached_cursor_and_respects_provider_deadline(self):
        calls = []
        throttled = False

        def http(url, **_args):
            calls.append(url)
            if throttled:
                raise ProviderError(
                    "raw provider response must stay private",
                    status=429,
                    retry_after=180,
                )
            if url.endswith("/files/chosen-folder"):
                return {"mimeType": "application/vnd.google-apps.folder"}
            if url.endswith("/files"):
                return {"files": []}
            self.fail(url)

        _, drive = self.connection("drive", http, source_folder_ids="chosen-folder")
        vault = Vault(self.directory / "vault", [drive])
        database = self.directory / "vault.sqlite3"
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript(
                "create table records(id text primary key,version integer,path text,data text);"
                "create table projection(path text primary key,hash text);"
            )
            vault.prepare(db)
            self.assertTrue(vault.sources(db)[0]["catching_up"])
            self.assertTrue(vault.has_backlog(db))
            vault.sync(db, {})
            initial = vault.sources(db)[0]["cursor"]
            throttled = True
            vault.sync(db, {})
            state = vault.sources(db)[0]
            self.assertEqual(state["status"], "error")
            self.assertFalse(state["catching_up"])
            self.assertFalse(vault.has_backlog(db))
            self.assertEqual(state["cursor"], initial)
            self.assertIn("rate limit", state["detail"])
            self.assertNotIn("raw provider", state["detail"])
            deadline = datetime.fromisoformat(state["retry_at"])
            self.assertGreater((deadline - datetime.now(UTC)).total_seconds(), 178)
            issued = len(calls)
            vault.sync(db, {})
            self.assertEqual(len(calls), issued)
        with closing(sqlite3.connect(database)) as db, db:
            self.assertFalse(vault.plan_sync(db).pulls)
            db.execute("update vault_source_retry set retry_at=0")
            throttled = False
            vault.sync(db, {})
            state = vault.sources(db)[0]
            self.assertEqual(state["status"], "connected")
            self.assertFalse(state["catching_up"])
            self.assertFalse(vault.has_backlog(db))
            self.assertNotIn("retry_at", state)

    def test_hubspot_incremental_deal_and_contact_associations(self):
        company = {"id": "5", "properties": {"name": "Acme", "domain": "acme.test"}}
        contact = {
            "id": "7",
            "properties": {"firstname": "Morgan", "email": "morgan@acme.test"},
        }
        deal = {
            "id": "9",
            "properties": {
                "dealname": "Expansion",
                "dealstage": "evaluation",
                "pipeline": "default",
            },
            "associations": {
                "companies": {"results": [{"id": "5"}]},
                "contacts": {"results": [{"id": "7"}]},
            },
        }

        def http(url, **kwargs):
            if url == HUBSPOT + "/pipelines/deals":
                return {
                    "results": [
                        {
                            "id": "default",
                            "label": "Enterprise",
                            "stages": [
                                {"id": "evaluation", "label": "Evaluation"},
                                {"id": "pilot", "label": "Pilot"},
                            ],
                        }
                    ]
                }
            route = url.removeprefix(HUBSPOT + "/objects/")
            if route.endswith("/search"):
                self.assertEqual(
                    kwargs["payload"]["filterGroups"][0]["filters"][0]["operator"],
                    "GTE",
                )
                return (
                    {"total": 1, "results": [{"id": "9"}]}
                    if route == "deals/search"
                    else {"total": 0, "results": []}
                )
            if route == "deals/9":
                return {
                    **deal,
                    "properties": {**deal["properties"], "dealstage": "pilot"},
                }
            if route in ("companies/5", "contacts/7"):
                return {"companies/5": company, "contacts/7": contact}[route]
            return {
                "results": {
                    "companies": [company],
                    "contacts": [contact],
                    "deals": [deal],
                    "notes": [],
                }[route]
            }

        _, crm = self.connection("hubspot", http, portal_id="247")
        initial = crm.pull({}, {})
        mapped = {row["source_id"]: row for row in initial.changes}
        self.assertEqual(mapped["deals/9"]["org"], "Acme")
        self.assertEqual(mapped["deals/9"]["deal_id"], "9")
        self.assertEqual(
            mapped["deals/9"]["url"],
            "https://app.hubspot.com/contacts/247/record/0-3/9",
        )
        self.assertEqual(
            mapped["deals/9"]["participants"][0]["email"], "morgan@acme.test"
        )
        [change] = crm.pull({}, initial.cursor).changes
        self.assertIn("Stage: Pilot", change["body"])
        self.assertIn("Pipeline: Enterprise", change["body"])

    def test_notion_nested_blocks_and_version_guard_on_search_rebuild(self):
        calls = []
        state = {"listed": True, "exists": True}
        page = {
            "id": "page",
            "last_edited_time": "2026-06-30T00:00:00.000Z",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Messaging guide"}]}
            },
        }

        def http(url, **kwargs):
            calls.append(url)
            self.assertEqual(kwargs["headers"]["Notion-Version"], "2025-09-03")
            if url.endswith("/search"):
                return {"results": [page] if state["listed"] else [], "has_more": False}
            if url.endswith("blocks/page/children"):
                return {
                    "results": [
                        {
                            "type": "toggle",
                            "toggle": {"rich_text": [{"plain_text": "Objections"}]},
                            "id": "sub",
                            "has_children": True,
                        }
                    ],
                    "has_more": False,
                }
            if url.endswith("blocks/sub/children"):
                return {
                    "results": [
                        {
                            "type": "paragraph",
                            "paragraph": {
                                "rich_text": [{"plain_text": "Explain the pilot."}]
                            },
                            "id": "line",
                        }
                    ],
                    "has_more": False,
                }
            if url.endswith("/pages/page") and state["exists"]:
                return page
            raise ProviderError("Not found", 404)

        _, notion = self.connection("notion", http)
        initial = notion.pull({}, {})
        self.assertIn("Explain the pilot.", initial.changes[0]["body"])
        self.assertEqual(notion.pull({}, initial.cursor).changes, [])
        self.assertEqual(calls.count(NOTION + "/blocks/page/children"), 1)
        state["listed"] = False
        self.assertEqual(notion.pull({}, initial.cursor).changes, [])
        state["exists"] = False
        self.assertTrue(notion.pull({}, initial.cursor).changes[0]["deleted"])

    def test_asana_project_task_and_subtask_versions(self):
        state = {"when": "2026-07-01T00:00:00.000Z"}
        reads = []

        def http(url, **kwargs):
            route = url.removeprefix(ASANA + "/")
            if route == "projects/blue/tasks":
                return {
                    "data": [
                        {
                            "gid": "parent",
                            "modified_at": state["when"],
                            "num_subtasks": 1,
                        }
                    ]
                }
            if route == "tasks/parent/subtasks":
                return {
                    "data": [
                        {"gid": "child", "modified_at": "2026-06-30T00:00:00.000Z"}
                    ]
                }
            if route == "tasks/child/subtasks":
                return {"data": []}
            if route in ("tasks/parent", "tasks/child"):
                reads.append(route)
                self.assertIn("dependencies.gid", kwargs["query"]["opt_fields"])
                return {
                    "data": {
                        "gid": route.split("/")[-1],
                        "name": "Plan the call",
                        "due_on": "2026-07-03",
                        "notes": state["when"],
                        **({
                            "projects": [{"gid": "blue", "name": "Project Blue"}],
                            "resource_subtype": "milestone",
                            "dependencies": [{"gid": "child"}],
                        } if route == "tasks/parent" else {}),
                    }
                }
            self.fail(url)

        _, asana = self.connection("asana", http, project_ids="blue")
        initial = asana.pull({}, {})
        self.assertEqual(set(initial.cursor["inventory"]), {"parent", "child"})
        self.assertEqual(initial.cursor["state"]["project_names"], {"blue": "Project Blue"})
        parent = next(row for row in initial.changes if row["source_id"] == "parent")
        self.assertTrue(parent["asana_milestone"])
        self.assertEqual(parent["asana_dependencies"], ["child"])
        self.assertEqual(parent["asana_projects"], [{"id": "blue", "name": "Project Blue"}])
        initial.cursor["state"].pop("project_fields")
        reads.clear()
        migrated = asana.pull({}, initial.cursor)
        self.assertEqual(set(reads), {"tasks/parent", "tasks/child"})
        self.assertEqual(migrated.cursor["state"]["project_fields"], 1)
        state["when"] = "2026-07-02T00:00:00.000Z"
        [change] = asana.pull({}, migrated.cursor).changes
        self.assertEqual(change["source_id"], "parent")
        self.assertIn("Due: 2026-07-03", change["body"])

    def test_slack_channel_history_includes_threads_and_removes_missing_recent_messages(
        self,
    ):
        deleted = False
        stamp = "1782777600.100001"

        def http(url, **kwargs):
            route = url.removeprefix(SLACK + "/")
            if route == "auth.test":
                return {
                    "ok": True,
                    "team_id": "example-team",
                    "url": "https://example-team.slack.com/",
                }
            if route == "conversations.history":
                self.assertEqual(kwargs["query"]["channel"], "C123")
                return {
                    "ok": True,
                    "messages": []
                    if deleted
                    else [
                        {
                            "ts": stamp,
                            "text": "Pilot starts on July 2.",
                            "reply_count": 1,
                        }
                    ],
                }
            if route == "conversations.replies":
                self.assertEqual(kwargs["query"]["ts"], stamp)
                return {
                    "ok": True,
                    "messages": [
                        {"ts": stamp, "text": "Pilot starts on July 2."},
                        {"ts": "1782777600.200002", "text": "Morgan owns kickoff."},
                    ],
                }
            self.fail(url)

        _, slack = self.connection("slack", http, channel_ids="C123")
        initial = slack.pull({}, {})
        self.assertIn("Morgan owns kickoff.", initial.changes[0]["body"])
        self.assertEqual(
            initial.changes[0]["url"],
            "https://example-team.slack.com/archives/C123/p1782777600100001",
        )
        deleted = True
        initial.cursor["state"]["channels"]["C123"]["audited"] = 0
        delta = slack.pull({}, initial.cursor)
        self.assertTrue(delta.changes[0]["deleted"])

    def test_fireflies_transcript_from_graphql_and_date_delta(self):
        calls = []

        def http(url, **kwargs):
            self.assertEqual(url, FIREFLIES)
            body = kwargs["payload"]
            calls.append(body)
            if body["query"].startswith("query Transcripts"):
                return {
                    "data": {
                        "transcripts": [
                            {
                                "id": "meeting",
                                "title": "Kickoff",
                                "date": 1782777600000,
                                "transcript_url": "https://example.test/kickoff",
                            }
                        ]
                    }
                }
            return {
                "data": {
                    "transcript": {
                        "title": "Kickoff",
                        "date": 1782777600000,
                        "participants": ["morgan@acme.test"],
                        "summary": {"overview": "Introductions"},
                        "sentences": [
                            {
                                "speaker_name": "Morgan",
                                "text": "We'll schedule the pilot.",
                            }
                        ],
                    }
                }
            }

        _, fireflies = self.connection("transcripts", http)
        initial = fireflies.pull({}, {})
        self.assertIn("Morgan: We'll schedule the pilot.", initial.changes[0]["body"])
        self.assertEqual(initial.changes[0]["domain"], "acme.test")
        self.assertEqual(fireflies.pull({}, initial.cursor).changes, [])
        self.assertIn("from", calls[-1]["variables"])
        self.assertEqual(len(calls), 3)

    def test_dragon_mcp_reads_only_and_persists_task_checkpoints(self):
        calls = []

        def http(url, **kwargs):
            self.assertEqual(url, DRAGON_URL)
            self.assertEqual(kwargs["response"], "mcp")
            params = kwargs["payload"]["params"]
            name = params["name"]
            calls.append(name)
            result = {"projects": []}
            if name == "tasks_list":
                matching = params["arguments"] == {"limit": 50}
                result = {
                    "tasks": [{"id": "task", "updatedAt": "2026-06-30T00:00:00Z"}]
                    if matching
                    else []
                }
            elif name == "tasks_get":
                result = {
                    "id": "task",
                    "updatedAt": "2026-06-30T00:00:00Z",
                    "title": "Review handoff",
                    "notes": "Discuss the July delivery date.",
                    "steps": [{"text": "Contact Morgan", "done": True}],
                }
            return {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result)}],
                },
            }

        _, dragon = self.connection("dragon", http)
        initial = dragon.pull({}, {})
        self.assertIn("- [x] Contact Morgan", initial.changes[0]["body"])
        self.assertEqual(dragon.pull({}, initial.cursor).changes, [])
        self.assertEqual(calls.count("tasks_get"), 1)
        self.assertTrue(all(name.endswith(("_list", "_get")) for name in calls))

    def test_mcp_transport_selects_matching_sse_result(self):
        stream = b'event: message\ndata: {"jsonrpc":"2.0","method":"progress"}\n\ndata: {"id":9}\n\ndata: {"id":"request","result":{}}'
        self.assertEqual(
            json.loads(_mcp_response(stream, "request")),
            {"id": "request", "result": {}},
        )


if __name__ == "__main__":
    unittest.main()
