"""Event-centered preparation and transcript review from cached sources."""

import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from judgments import (
    SPEAKER,
    confirmed_task,
    evidence_from,
    task_evidence,
    transcript_text,
)
from outputs import task_items
from vault import digest
from workflow_evidence import snapshot

CALENDAR = "Google Calendar"
TRANSCRIPTS = "Meeting transcripts"
PREP_SOURCES = {
    "Gmail",
    "Slack",
    "Google Drive",
    "Notion",
    "Local folders",
    "HubSpot",
    TRANSCRIPTS,
}
SCHEMA = """
create table if not exists meeting_workspaces(
    event text primary key, entry text not null unique
);
"""
DECISION = re.compile(
    r"\b(?:decided|approved|agreed|confirmed|selected|ruled out)\b", re.IGNORECASE
)
OPEN = re.compile(
    r"\b(?:still open|open question|unresolved|not (?:yet )?(?:decided|approved|agreed|confirmed)|"
    r"undecided|could|might|suggest(?:ed|ion)?|should we|who will|not sure|need to know)\b",
    re.IGNORECASE,
)
ACTOR_UNKNOWN = re.compile(
    r"\b(?:someone|somebody|we|the team)\s+(?:will|should|must|needs? to)\b",
    re.IGNORECASE,
)
COMMON = {
    "with",
    "team",
    "weekly",
    "meeting",
    "review",
    "project",
    "call",
    "intro",
    "status",
}
UNKNOWN_SPEAKERS = {"speaker", "unknown", "unknown speaker", "participant"}


def _label(body, name):
    match = re.search(rf"^{name}: ([^\n]+)", body.split("\n\n", 1)[0], re.MULTILINE)
    return match[1].strip() if match else ""


def _moment(value):
    if not value:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _words(text):
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _participants(note):
    return {
        person["email"].strip().casefold(): person.get("name", "")
        for person in note.get("participants", [])
        if person.get("email")
    }


def calendar_event(note):
    return {
        "id": note["id"],
        "title": note["title"],
        "starts": _label(note["body"], "Starts"),
        "ends": _label(note["body"], "Ends"),
        "location": _label(note["body"], "Location"),
        "organizer": _label(note["body"], "Organizer"),
        "observed": note.get("last_synced"),
        "attendees": [
            {"email": email, "name": name}
            for email, name in sorted(_participants(note).items())
        ],
    }


def _same_day(start, recorded):
    if isinstance(start, datetime):
        local = (
            recorded.astimezone(start.tzinfo).date()
            if isinstance(recorded, datetime)
            else recorded
        )
        return start.date() == local
    return start == (recorded.date() if isinstance(recorded, datetime) else recorded)


def transcript_candidates(event, records):
    start = _moment(_label(event["body"], "Starts"))
    title = _words(event["title"])
    people = _participants(event)
    candidates = []
    for note in records.values():
        if note["source"] != TRANSCRIPTS or not _spoken_text(note):
            continue
        recorded = _moment(note.get("meeting_date") or note.get("modified_at"))
        if not start or not recorded or not _same_day(start, recorded):
            continue
        words = _words(note["title"])
        near = (
            isinstance(start, datetime)
            and isinstance(recorded, datetime)
            and abs(start - recorded) <= timedelta(minutes=90)
        )
        same_title = bool(title) and re.findall(
            r"[^\W_]+", event["title"].casefold()
        ) == re.findall(r"[^\W_]+", note["title"].casefold())
        overlapping_people = bool(people.keys() & _participants(note).keys())
        if same_title or (near and overlapping_people and (title & words) - COMMON):
            candidates.append(
                {
                    "id": note["id"],
                    "title": note["title"],
                    "date": note.get("meeting_date") or note.get("modified_at"),
                    "observed": note.get("last_synced"),
                    "reason": "Title and start time match"
                    if same_title and near
                    else "Title and date match"
                    if same_title
                    else "Time and a participant match",
                    "clear": same_title and near,
                }
            )
    return sorted(
        candidates, key=lambda row: (not row["clear"], row["date"], row["id"])
    )


def suggested_related(event, records):
    event_terms = _words(event["title"]) - COMMON
    links = {
        item.rstrip(".,)") for item in re.findall(r"https://[^\s<>\"']+", event["body"])
    }
    candidates = []
    for note in records.values():
        if note["source"] not in PREP_SOURCES or not note.get("body"):
            continue
        note_words = _words(note["title"])
        original = note.get("url", "")
        linked = original in links and urlsplit(original).scheme == "https"
        shared = event_terms & note_words
        if linked or len(shared) >= 2:
            candidates.append(
                (not linked, -len(shared), note["title"].casefold(), note)
            )
    candidates.sort(key=lambda row: (*row[:3], row[3]["id"]))
    return [
        {
            "id": note["id"],
            "title": note["title"],
            "source": note["source"],
            "reason": "Linked from the calendar event"
            if not unlinked
            else "Related title",
        }
        for unlinked, _, _, note in candidates[:10]
    ]


def evidence_sections(notes, *, recap=False):
    sections = {"decisions": [], "questions": [], "context": [], "commitments": []}
    for note in notes:
        facts = evidence_from([note], brief=True)
        for fact in facts:
            if (
                fact.text.endswith("?")
                or OPEN.search(fact.text)
                or (
                    recap
                    and (ACTOR_UNKNOWN.search(fact.text) or _anonymous(fact.owner))
                )
            ):
                section = "questions"
            elif DECISION.search(fact.text):
                section = "decisions"
            else:
                section = "context"
            if len(sections[section]) < 5:
                sections[section].append(
                    {
                        "text": fact.text,
                        "speaker": fact.owner,
                        "source": note["id"],
                    }
                )
        if recap:
            for fact in task_evidence([note]):
                if _anonymous(fact.owner):
                    continue
                if not (line := confirmed_task(fact)):
                    continue
                for task in task_items(line, {note["id"]}, explicit=True):
                    sections["commitments"].append(
                        {**task, "text": fact.text, "source": note["id"]},
                    )
    groups = {}
    for task in sections["commitments"]:
        groups.setdefault(task["title"].casefold().strip(), []).append(task)
    for group in groups.values():
        owners = {task["owner"].casefold() for task in group if task["owner"]}
        deadlines = {task["due"].casefold() for task in group if task["due"]}
        for task in group:
            task["owner_conflict"] = len(owners) > 1
            task["due_conflict"] = len(deadlines) > 1
    return sections


def reviewed_records(data, records):
    """Require the same saved sources when asking the existing draft queue to write."""
    pack = []
    for captured in data:
        current = records.get(captured["id"])
        if current is None or digest(current["body"]) != captured["digest"]:
            raise ValueError(
                "Review the changed or unavailable meeting sources and save before drafting."
            )
        if captured["content_available"]:
            pack.append(current)
    if not pack:
        raise ValueError("Choose readable sources for this draft.")
    return pack


def _spoken_text(note):
    if note.get("transcript_available") is False:
        return ""
    lines = transcript_text(note["body"]).splitlines()
    for index, line in enumerate(lines):
        if (speaker := SPEAKER.match(line)) and speaker["name"].casefold() not in {
            "summary",
            "overview",
            "action items",
        }:
            return "\n".join(lines[index:]).strip()
    return ""


def _anonymous(name):
    key = name.casefold().strip()
    return key in UNKNOWN_SPEAKERS or re.fullmatch(r"(?:speaker|participant) \d+", key)


def _transcript_for_drafting(note, *, named_only=False):
    body = _spoken_text(note)
    if named_only:
        lines = []
        named = False
        for line in body.splitlines():
            if speaker := SPEAKER.match(line):
                named = not _anonymous(speaker["name"])
            if named:
                lines.append(line)
        body = "\n".join(lines).strip()
    if not body:
        raise ValueError("This source has no attributed transcript available.")
    return {**note, "body": body, "source_digest": digest(note["body"])}


def normalize(event, data, records, previous=None):
    if not isinstance(data, dict):
        raise TypeError("Enter the meeting notes or select evidence to save.")
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 8000:
        raise ValueError("Enter notes of up to 8,000 characters.")
    transcript_id = data.get("transcript", "")
    selected = data.get("related", [])
    if (
        not isinstance(transcript_id, str)
        or not isinstance(selected, list)
        or len(selected) > 10
        or any(not isinstance(identity, str) for identity in selected)
    ):
        raise ValueError("Select a transcript and up to 10 preparation sources.")
    transcript = records.get(transcript_id)
    prior = (previous or {}).get("transcript") or {}
    refresh = data.get("refresh") is True
    if transcript_id and transcript_id == prior.get("id") and not refresh:
        selected_transcript = prior
    elif transcript_id:
        if (
            not transcript
            or transcript["source"] != TRANSCRIPTS
            or not _spoken_text(transcript)
        ):
            raise ValueError("Choose an available meeting transcript.")
        selected_transcript = snapshot(transcript)
    else:
        selected_transcript = None
    related = []
    old_related = {item["id"]: item for item in (previous or {}).get("related", [])}
    for identity in dict.fromkeys(selected):
        if identity == transcript_id:
            continue
        if identity in old_related and not refresh:
            related.append(old_related[identity])
            continue
        record = records.get(identity)
        if not record or record["source"] not in PREP_SOURCES:
            raise ValueError("Choose available preparation sources from the vault.")
        related.append(snapshot(record))
    return {
        "title": event["title"],
        "event": calendar_event(event),
        "calendar": snapshot(event),
        "notes": notes.strip(),
        "transcript": selected_transcript,
        "related": related,
    }


def _availability(captured, records):
    if not captured:
        return None
    current = records.get(captured["id"])
    if current is None:
        return {
            "id": captured["id"],
            "source": captured["source"],
            "availability": "unavailable",
        }
    state = "cached" if digest(current["body"]) == captured["digest"] else "updated"
    return {**captured, "availability": state}


def saved_identity(db, event):
    row = db.execute(
        "select entry from meeting_workspaces where event=?", (event,)
    ).fetchone()
    return row["entry"] if row else None


def detail(calendar, saved, records, coverage):
    profile = calendar_event(calendar) if calendar else saved["event"]
    candidates = transcript_candidates(calendar, records) if calendar else []
    chosen = _availability((saved or {}).get("transcript"), records)
    related = [
        _availability(record, records) for record in (saved or {}).get("related", [])
    ]
    prep_notes = [
        records[item["id"]]
        for item in related
        if item["availability"] == "cached" and item["content_available"]
    ]
    recap = (
        evidence_sections([_transcript_for_drafting(records[chosen["id"]])], recap=True)
        if chosen and chosen["availability"] == "cached"
        else None
    )
    return {
        "event": {**profile, "availability": "cached" if calendar else "unavailable"},
        "revision": (saved or {}).get("revision"),
        "saved_at": (saved or {}).get("saved"),
        "notes": (saved or {}).get("notes", ""),
        "transcript": chosen,
        "related": related,
        "candidates": candidates,
        "suggested_transcript": candidates[0]["id"]
        if len(candidates) == 1 and candidates[0]["clear"]
        else "",
        "suggested_related": suggested_related(calendar, records) if calendar else [],
        "prep": evidence_sections(prep_notes),
        "recap": recap,
        "coverage": coverage,
    }


def prepare(saved, calendar, records, args):
    action = args["action"]
    event = saved["event"]
    label = event["title"]
    if not calendar:
        raise ValueError("The calendar event is unavailable.")
    [event_note] = reviewed_records([saved["calendar"]], records)
    if action == "draft_meeting_prep":
        if not saved["related"]:
            raise ValueError(
                "Choose preparation sources and save before drafting a brief."
            )
        related = reviewed_records(saved["related"], records)
        pack = [
            event_note,
            *(
                _transcript_for_drafting(note)
                if note["source"] == TRANSCRIPTS
                else note
                for note in related
            ),
        ]
        return {
            "kind": "brief",
            "label": "meeting-prep",
            "title": f"Meeting preparation · {label}",
            "pack": pack,
        }
    if action not in {
        "draft_meeting_recap",
        "draft_meeting_email",
        "draft_meeting_tasks",
    }:
        raise ValueError("Choose a meeting draft type.")
    if not saved["transcript"]:
        raise ValueError("Link a transcript before preparing a recap, email or tasks.")
    [note] = reviewed_records([saved["transcript"]], records)
    transcript = _transcript_for_drafting(note)
    if action == "draft_meeting_recap":
        return {
            "kind": "brief",
            "label": "meeting-recap",
            "title": f"Meeting recap · {label}",
            "pack": [transcript],
        }
    if action == "draft_meeting_tasks":
        commitments = evidence_sections([transcript], recap=True)["commitments"]
        if not commitments:
            raise ValueError(
                "No confirmed commitments with known owners were found in the transcript."
            )
        if any(task["owner_conflict"] or task["due_conflict"] for task in commitments):
            raise ValueError(
                "Review the conflicting owners or due dates in the transcript before drafting tasks."
            )
        return {
            "kind": "task",
            "label": "meeting-tasks",
            "title": f"Meeting tasks · {label}",
            "pack": [_transcript_for_drafting(note, named_only=True)],
        }
    recipient = args.get("recipient", "")
    attendees = {row["email"]: row["name"] for row in event["attendees"]}
    if not isinstance(recipient, str) or recipient not in attendees:
        raise ValueError("Choose a scheduled attendee for the Gmail draft.")
    return {
        "kind": "email",
        "label": "meeting-email",
        "title": f"{label} follow-up",
        "pack": [_transcript_for_drafting(note, named_only=True), event_note],
        "profile": {
            "person": attendees[recipient],
            "email": recipient,
            "org": "Local workspace",
            "deal": "",
            "topic": label,
        },
    }
