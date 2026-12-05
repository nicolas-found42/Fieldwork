"""Decision records and their user-selected evidence."""

from datetime import date

from cloud_google_sources import DRIVE_CONTENT_UNAVAILABLE
from vault import digest

FIELDS = {
    "title": ("Title", 160),
    "outcome": ("Outcome", 1000),
    "rationale": ("Rationale", 1800),
    "condition": ("Prerequisites", 1200),
    "owner": ("Owner", 160),
    "review_date": ("Review date", 10),
}
ROLES = {
    "discussion": "Discussion",
    "approval": "Approval",
    "condition": "Prerequisite",
    "support": "Supporting document",
    "task": "Follow-through task",
}
STATUS = {"pending": "Pending", "recorded": "Approval recorded"}
TASK_SOURCES = {"Asana", "Taming the Dragon"}


def sources(vault, db):
    return {
        note["id"]: note
        for note in vault.evidence(db)
        if note.get("authority") in ("human", "provider")
        and note.get("folder") != "outputs"
        and (note.get("folder") != "sessions" or note.get("note_kind") == "decision")
    }


def snapshot(note):
    body = note["body"]
    return {
        "id": note["id"],
        "title": note["title"],
        "source": note["source"],
        "url": note.get("url", ""),
        "observed": note.get("last_synced"),
        "modified": note.get("modified_at") or note.get("updated_at"),
        "digest": digest(body),
        "body": body[:4000],
        "truncated": len(body) > 4000,
        "content_available": bool(body.strip())
        and not (
            note["source"] == "Google Drive"
            and body.rstrip().endswith(DRIVE_CONTENT_UNAVAILABLE)
        ),
    }


def normalize(data, current_sources, previous=None):
    if not isinstance(data, dict):
        raise TypeError("Enter the decision fields before saving.")
    fields = {}
    for key, (label, limit) in FIELDS.items():
        value = data.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError(f"{label} must be at most {limit:,} characters.")
        fields[key] = value.strip()
    if not fields["title"]:
        raise ValueError("Enter a title for the decision.")
    review_date = fields["review_date"]
    if review_date:
        try:
            if date.fromisoformat(review_date).isoformat() != review_date:
                raise ValueError
        except ValueError:
            raise ValueError("Enter a valid review date.") from None
    status = data.get("status", "pending")
    if status not in STATUS:
        raise ValueError("Choose a decision status.")
    selected = data.get("evidence", {})
    if not isinstance(selected, dict) or set(selected) - ROLES.keys():
        raise ValueError("Choose a source for each evidence role.")
    previous = (previous or {}).get("evidence", {})
    evidence = {}
    for role, identity in selected.items():
        if not identity:
            continue
        if not isinstance(identity, str):
            raise TypeError("Choose a source from the vault.")
        old = previous.get(role, {})
        # An ordinary edit keeps the cited revision even when the vault has changed.
        if old.get("id") == identity and data.get("refresh") is not True:
            evidence[role] = old
            continue
        note = current_sources.get(identity)
        if note is None:
            raise ValueError("A selected source is no longer available in the vault.")
        if role == "task" and note["source"] not in TASK_SOURCES:
            raise ValueError("Choose an Asana or Taming the Dragon task.")
        evidence[role] = snapshot(note)
    if status == "recorded":
        if not fields["outcome"] or not evidence.get("approval", {}).get(
            "content_available"
        ):
            raise ValueError("Record the outcome and cite the approval before saving.")
        if fields["condition"] and not evidence.get("condition", {}).get(
            "content_available"
        ):
            raise ValueError("Cite the prerequisite to record a conditional approval.")
    return {**fields, "status": status, "evidence": evidence}


def available_version(version, current_sources):
    evidence = {}
    for role, captured in version["evidence"].items():
        current = current_sources.get(captured["id"])
        if current is None:
            evidence[role] = {
                "id": captured["id"],
                "source": captured["source"],
                "observed": captured["observed"],
                "availability": "unavailable",
            }
        else:
            evidence[role] = {
                **captured,
                "availability": (
                    "cached" if snapshot(current) == captured else "updated"
                ),
            }
            if role == "task" and evidence[role]["availability"] == "updated":
                evidence[role]["current"] = snapshot(current)
    return {**version, "evidence": evidence}
