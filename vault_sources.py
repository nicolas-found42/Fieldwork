"""Source adapters and the vault's normalized pull contract."""

import re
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
SHARING_FIELDS = ("visibility", "audience")
RESTRICTED_SHARING = frozenset(
    {
        "private",
        "internal",
        "internal-only",
        "confidential",
        "restricted",
        "restricted-internal",
        "seller-only",
        "do-not-forward",
        "team-only",
    }
)


def sharing_fields(*sources):
    """Return explicit audience labels, preserving restrictions across layers."""
    labels = {}
    for source in sources:
        for key in SHARING_FIELDS:
            value = source.get(key)
            values = value if isinstance(value, list) else [value]
            for item in values:
                if not isinstance(item, str):
                    continue
                label = re.sub(r"[\s_]+", "-", item.strip().casefold())
                if label and labels.get(key) not in RESTRICTED_SHARING:
                    labels[key] = label
    return labels


def sharing_restricted(record):
    return any(label in RESTRICTED_SHARING for label in sharing_fields(record).values())


@dataclass(frozen=True)
class RetryablePull:
    detail: str
    delay: int = 0


@dataclass(frozen=True)
class Pull:
    changes: list
    cursor: dict
    retry: RetryablePull | None = None


class Connector(Protocol):
    name: str

    def pull(self, remote: dict, cursor: dict) -> Pull:
        """Return normalized changes and the cursor covering them.

        Live adapters declare `simulated = False`. Each change has a stable
        provider `source_id`. Upserts include title/body and may add entity
        hints. Deleted records need only `source_id` and `deleted = True`.
        """


class SimulatedConnector:
    simulated = True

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
    labels = set(record.get("labels", ()))
    headers = {
        key.casefold(): str(value).casefold().strip()
        for key, value in record.get("headers", {}).items()
    }
    sender = str(record.get("sender", "")).casefold()
    automated = headers.get("auto-submitted", "no") not in ("", "no")
    return (
        record.get("classification")
        in {
            "newsletter",
            "automation",
            "notification",
        }
        or bool(labels.intersection({"SPAM", "TRASH", "CATEGORY_PROMOTIONS"}))
        or (
            headers.get("precedence") in {"bulk", "list"}
            and "list-unsubscribe" in headers
        )
        or (automated and any(token in sender for token in ("noreply", "no-reply")))
        or title.startswith(
            (
                "weekly newsletter",
                "daily digest",
                "automated notification",
                "out of office",
            )
        )
    )


def mail_relevance(record):
    """Rank direct correspondence above ambiguous, unsolicited threads."""
    if record.get("classification") == "correspondence":
        return 0.9
    if record.get("org") or record.get("person"):
        return 0.75
    return 0.5
