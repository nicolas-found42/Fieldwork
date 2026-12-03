"""Simulated source adapters. The vault consumes the same cursor/pull contract for each provider."""

from dataclasses import dataclass
from typing import Protocol

from scenarios import CASES, source_records

SOURCE_NAMES = (
    "Gmail",
    "Google Calendar",
    "Google Drive",
    "HubSpot",
    "Notion",
    "Asana",
    "Slack",
    "Meeting transcripts",
    "Local folders",
    "Taming the Dragon",
)
FIXTURE_IDS = {
    f"{account}-{suffix}" for account in CASES for suffix in ("mail", "deal", "call")
}


@dataclass(frozen=True)
class Pull:
    changes: list
    cursor: dict


class Connector(Protocol):
    name: str

    def pull(self, remote: dict, cursor: dict) -> Pull:
        """Return normalized changes and the cursor covering them."""


class SimulatedConnector:
    def __init__(self, name):
        self.name = name

    def pull(self, remote, cursor):
        changes = [
            row
            for row in mock_records(remote)
            if row["source"] == self.name and row["version"] > cursor.get(row["id"], 0)
        ]
        return Pull(changes, {**cursor, **{r["id"]: r["version"] for r in changes}})


def mock_records(remote):
    legacy = source_records({account: remote.get(account, 0) for account in CASES})
    modification_times = remote.get("_modified_at", {})
    for record in legacy:
        account = record["id"].rsplit("-", 1)[0]
        observed = modification_times.get(record["source"], {}).get(account)
        yield with_observed_time(record, observed if record["version"] > 1 else None)
    provider_state = remote.get("_providers", {})
    for account, case in CASES.items():
        topic = case["topic"].casefold()
        deal = case["deal"]
        given, family = case["person"].split(maxsplit=1)
        documents = (
            (
                "calendar",
                "Google Calendar",
                "meetings",
                "Account review",
                f"The calendar holds a review of the {topic} with {case['person']}.",
                f"The {topic} review with {case['person']} was moved. Confirm a new time before circulating it.",
            ),
            (
                "drive-doc",
                "Google Drive",
                "docs",
                f"{deal} working notes",
                f"The working notes cover the {topic} and the details to confirm with the team.",
                f"The {topic} working notes request review of the next steps before sharing.",
            ),
            (
                "drive-sheet",
                "Google Drive",
                "docs",
                "Trial tracking sheet",
                "The trial tracking sheet has fields for the owner's feedback and the next review.",
                "The trial tracking sheet now separates open questions from confirmed feedback.",
            ),
            (
                "drive-deck",
                "Google Drive",
                "docs",
                "Opportunity slides",
                f"The slides cover the purpose of the {topic} and questions for the reviewers.",
                "The slide outline requests a version that can be circulated after the review.",
            ),
            (
                "notion",
                "Notion",
                "plans",
                "Positioning notes",
                f"Lead with the team's workflow for the {topic}. Keep evaluation and commercial terms separate.",
                "The positioning notes now ask for feedback about the handoff between reviewers.",
            ),
            (
                "asana",
                "Asana",
                "docs",
                "Review task",
                f"The {topic} review task is open. Use it to track internal feedback.",
                f"The {topic} review task is awaiting internal feedback.",
            ),
            (
                "slack",
                "Slack",
                "docs",
                "Account team discussion",
                f"The account team is collecting internal questions for the {topic} discussion.",
                f"The account team wants to keep the open {topic} questions in one review note.",
            ),
            (
                "plan",
                "Local folders",
                "plans",
                "Business plan excerpt",
                f"The plan for the {topic} records operating goals and assumptions before a larger rollout.",
                "The plan now records questions to settle before a decision on a larger rollout.",
            ),
            (
                "dragon",
                "Taming the Dragon",
                "docs",
                "Work plan item",
                f"The work plan tracks the open {topic} review and its follow-ups.",
                f"The work plan now records the {topic} follow-ups separately from the review.",
            ),
        )
        for suffix, source, folder, title, body, update in documents:
            revision = provider_state.get(source, {}).get(account, 0)
            record = {
                "id": f"{account}-{suffix}",
                "source": source,
                "folder": folder,
                "title": title,
                "body": update if revision else body,
                "version": revision + 1,
                "account": account,
                "org": case["org"],
                "person": f"{given[0]}. {family}"
                if source == "Google Calendar"
                else case["person"],
                "email": case["email"],
                "deal": deal,
                "deal_id": f"{account}-deal",
                **(
                    {"modified_at": "2026-01-01T00:00:00+00:00"}
                    if suffix == "plan" and not revision
                    else {}
                ),
            }
            observed = modification_times.get(source, {}).get(account)
            yield with_observed_time(record, observed if revision else None)
        revision = provider_state.get("Gmail", {}).get(account, 0)
        if revision:
            record = {
                "id": f"{account}-reply",
                "source": "Gmail",
                "folder": "email",
                "title": "New customer reply",
                "body": case["update"],
                "version": revision,
                "account": account,
                "org": case["org"],
                "person": case["person"],
                "email": case["email"],
                "deal": deal,
                "deal_id": f"{account}-deal",
            }
            yield with_observed_time(
                record, modification_times.get("Gmail", {}).get(account)
            )
    yield from remote.get("_records", {}).values()


def with_observed_time(record, stamp):
    if isinstance(stamp, str) and stamp:
        return dict(record, modified_at=stamp, modification_observed=True)
    return record


def is_noise(record):
    """Drop high-confidence automated mail while keeping its cursor."""
    if record["source"] != "Gmail":
        return False
    title = record["title"].strip().casefold()
    return record.get("classification") in {
        "newsletter",
        "automation",
        "notification",
    } or title.startswith(
        ("weekly newsletter", "daily digest", "automated notification", "out of office")
    )
