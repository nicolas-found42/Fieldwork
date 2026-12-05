import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from attention import build

LOCAL_TIME = datetime(2026, 12, 5, 10, tzinfo=ZoneInfo("America/New_York"))
OWN_EMAIL = "operator@example.test"
ASANA_URL = "https://app.asana.com/0/example-project/example-task"


def fixture(identity, source, title, body, **fields):
    return {
        "id": identity,
        "source": source,
        "title": title,
        "folder": "docs",
        "body": body,
        "authority": "provider",
        "last_synced": "2026-12-05T14:55:00Z",
        "modified_at": "2026-12-05T14:55:00Z",
        **fields,
    }


def gmail(identity, message, sender="Rowan Birch <birch@example.test>"):
    return fixture(
        identity,
        "Gmail",
        "Depot handoff",
        f"From: {sender}\nTo: {OWN_EMAIL}\nDate: 2026-12-05T14:00:00Z\n\n{message}",
        folder="email",
        url=f"https://mail.google.com/mail/?authuser={OWN_EMAIL}#all/{identity}",
    )


def asana(identity="asana", owner="Rowan Birch", due="2026-12-05", status="Open"):
    return fixture(
        identity,
        "Asana",
        "Send the depot map",
        f"Status: {status}\nDue: {due}",
        url=ASANA_URL
        if identity == "asana"
        else "https://app.asana.com/0/other/" + identity,
        participants=[{"name": owner}],
    )


class TodayTest(unittest.TestCase):
    def test_links_combine_references_and_keep_conflicting_owners_and_dates(self):
        promise = gmail(
            "promise", f"I will send the depot map by 2026-12-05.\n\n{ASANA_URL}"
        )
        slack = fixture(
            "reply",
            "Slack",
            "Depot project",
            "Rae Vale (2026-12-05T14:20:00Z)\n"
            "I will send the depot map by 2026-12-07.\n" + ASANA_URL,
        )
        unrelated = asana("other", "Dara Cole")
        results = build([promise, asana(), slack, unrelated], LOCAL_TIME)
        matches = {item["id"]: item for item in results}
        self.assertEqual(set(matches), {"asana", "other"})
        linked = matches["asana"]
        self.assertEqual(linked["match"], ["Matched by explicit task link"])
        self.assertEqual(
            [source["id"] for source in linked["sources"]],
            ["asana", "promise", "reply"],
        )
        self.assertEqual(
            [source["owner"] for source in linked["sources"]],
            ["Rowan Birch", "Rowan Birch", "Rae Vale"],
        )
        self.assertEqual(
            [source["due"] for source in linked["sources"]],
            ["2026-12-05", "2026-12-05", "2026-12-07"],
        )
        self.assertTrue(all(source["synced"] for source in linked["sources"]))
        [complete] = build([promise, asana(status="Complete")], LOCAL_TIME)
        self.assertEqual(complete["kind"], "complete")
        self.assertEqual(complete["sources"][0]["status"], "Complete")

    def test_unique_action_owner_and_deadline_can_match_but_titles_alone_cannot(self):
        promise = gmail("promise", "I will send the depot map by 2026-12-05.")
        [match] = build([promise, asana()], LOCAL_TIME)
        self.assertEqual(match["match"], ["Matched by action, owner, and due date"])
        results = build([promise, asana(), asana("second")], LOCAL_TIME)
        unlinked = next(row for row in results if row["id"] == "promise/0")
        self.assertEqual(
            [row["id"] for row in unlinked["candidates"]], ["asana", "second"]
        )
        results = build([promise, asana(owner="Rae Vale")], LOCAL_TIME)
        unlinked = next(row for row in results if row["id"] == "promise/0")
        self.assertEqual([row["id"] for row in unlinked["candidates"]], ["asana"])
        other_link = gmail(
            "promise",
            "I will send the depot map by 2026-12-05.\n\n"
            "https://app.asana.com/0/other/second",
        )
        results = build([other_link, asana(), asana("second", "Rae Vale")], LOCAL_TIME)
        self.assertFalse(next(row for row in results if row["id"] == "asana")["match"])
        self.assertEqual(
            next(row for row in results if row["id"] == "second")["match"],
            ["Matched by explicit task link"],
        )

    def test_schedule_timezone_and_incoming_latest_message(self):
        meeting = fixture(
            "meeting",
            "Google Calendar",
            "Review",
            "Starts: 2026-12-06T02:00:00Z\nEnds: 2026-12-06T02:30:00Z",
        )
        past = fixture(
            "past", "Google Calendar", "Past", "Starts: 2026-12-05T09:00:00Z"
        )
        incoming = gmail("request", "Could you check the delivery window?")
        answered = {
            **incoming,
            "id": "answered",
            "body": incoming["body"]
            + f"\n\n---\n\nFrom: {OWN_EMAIL}\nTo: birch@example.test\n\nAlready updated.",
        }
        slack = fixture(
            "slack",
            "Slack",
            "Dispatch",
            "Rae Vale (2026-12-05T14:20:00Z)\nCan you confirm the depot location?",
        )
        blocked = fixture(
            "blocked",
            "Taming the Dragon",
            "Wait for the address",
            "Status: Blocked\nDue: 2026-12-06",
            source_id="tasks/example",
        )
        project = {**blocked, "id": "project", "source_id": "projects/example"}
        items = build(
            [past, incoming, answered, slack, blocked, meeting, project], LOCAL_TIME
        )
        self.assertEqual(
            [item["id"] for item in items], ["meeting", "blocked", "request", "slack"]
        )
        self.assertEqual(items[0]["date"], "2026-12-05T21:00:00-05:00")
        self.assertEqual(items[0]["reason"], "A meeting is scheduled today.")
        self.assertEqual(items[1]["reason"], "The tracker records a blocker.")

    def test_slack_account_identifier_preserves_commitment_without_guessing_the_owner(
        self,
    ):
        note = fixture(
            "slack",
            "Slack",
            "Dispatch",
            "U012345 (2026-12-05T14:20:00Z)\nI will send the depot map.",
        )
        [item] = build([note], LOCAL_TIME)
        self.assertEqual(item["title"], "Send the depot map")
        self.assertIsNone(item["sources"][0]["owner"])
        self.assertEqual(item["sources"][0]["author"], "U012345")
