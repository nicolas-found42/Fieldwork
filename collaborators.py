"""Person-centered identity candidates and attributable cached contributions."""

import re
from email.utils import parseaddr

import journal
from vault import digest, now
from workflow_evidence import snapshot

SOURCES = set(journal.SOURCES) | {"HubSpot", "Shared journal"}
LABELS = {
    "authored": "Attributed author",
    "owned": "Document owner",
    "reviewed": "Attributed reviewer",
    "assigned": "Task assignee",
    "spoken": "Transcript speaker",
    "stated": "Explicitly stated responsibility",
    "mentioned": "Mentioned",
    "scheduled": "Scheduled participant",
    "sent": "Email sender",
    "posted": "Slack author",
    "identity": "Contact identity",
}
ATTRIBUTION = re.compile(
    r"^(?P<label>author|by|written by|reviewed by|mentioned|assigned to|owner):\s*(?P<person>.+)$",
    re.IGNORECASE,
)
RESPONSIBILITY = re.compile(
    r"^(?:role|responsibility):\s*(?P<person>.+?)\s+(?:—|–|-|\|)\s+(?P<role>.+)$",
    re.IGNORECASE,
)
SPEAKER = re.compile(r"^(?P<person>[^:\n]{2,100}):\s*(?P<text>.+)$")
SLACK_POST = re.compile(
    r"^(?P<person>.+?) \((?P<stamp>\d{4}-\d{2}-\d{2}T[^)]+)\)\n(?P<body>.+)",
    re.MULTILINE,
)
EMAIL = re.compile(r"[^\s<>,]+@[^\s<>,]+\.[^\s<>,]+")
ROLE_STATEMENT = re.compile(
    r"\bI (?:maintain|own|lead|am responsible for|am the)\b", re.IGNORECASE
)
PAGE = re.compile(r"^## Page \d+ \((?:text|OCR)\)$")
IGNORED_SPEAKERS = {
    "summary",
    "action items",
    "overview",
    "transcript",
    "start",
    "date",
}
STOP = frozenset(
    (
        "about",
        "been",
        "could",
        "does",
        "from",
        "have",
        "here",
        "into",
        "someone",
        "that",
        "their",
        "these",
        "this",
        "with",
        "worked",
        "working",
        "would",
        "your",
    )
)


def _terms(value):
    return {
        re.sub(r"(?:ing|ed|s)$", "", term) if len(term) > 5 else term
        for term in re.findall(r"[^\W_]{4,}", value.casefold())
        if term not in STOP
    }


def _text(value, label, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Enter {label} with at most {limit:,} characters.")
    return value.strip()


def eligible(note):
    source = note["source"]
    if source == "HubSpot":
        return note.get("source_id", "").startswith("contacts/")
    return source in SOURCES and note.get("classification") != "travel_confirmation"


def _person(raw):
    label, address = parseaddr(raw)
    if EMAIL.fullmatch(address):
        return label or address, address.casefold()
    return raw.strip(), ""


def _stamp(note):
    value = note.get("modified_at") or note.get("updated_at")
    return (value, "Source modification") if value else ("", "Date unavailable")


def _candidate(
    note,
    name,
    email,
    relation,
    quote,
    location,
    *,
    moment=None,
    responsibility="",
    handle="",
):
    same_email = email.casefold() if EMAIL.fullmatch(email or "") else ""
    name = _text(name or same_email, "a source name", 160)
    if not name:
        return None
    identity = (
        "email:" + same_email
        if same_email
        else f"{note['source']}:{note.get('source_connection_id') or note['id']}:{handle}"
        if handle
        else f"{note['id']}:{name.casefold()}"
    )
    quote = quote.strip()[:700]
    stamp, date_basis = moment or _stamp(note)
    unresolved = relation == "spoken" and bool(
        re.fullmatch(r"(?:speaker|participant|unknown)(?: \d+)?", name, re.IGNORECASE)
    )
    return {
        "id": digest("\0".join((note["id"], identity, relation, quote, location)))[:28],
        "identity": identity,
        "name": name,
        "email": same_email,
        "identity_basis": (
            "Unresolved speaker identity"
            if unresolved
            else "Explicit source email"
            if same_email
            else "Connector identifier"
            if handle
            else "Name-only source identity"
        ),
        "source_id": note["id"],
        "original_id": note.get("source_id", ""),
        "title": note["title"],
        "source": note["source"],
        "url": note.get("url", ""),
        "relation": relation,
        "quote": quote,
        "location": location,
        "date": stamp,
        "date_basis": date_basis,
        "observed": note.get("last_synced"),
        "responsibility": responsibility[:500],
        "digest": digest(note["body"]),
        "captured": now(),
    }


def _identity_fields(note):
    fields = {}
    for row in note["body"].splitlines():
        key, _, value = row.partition(": ")
        if key in ("Name", "Role", "Company", "Email"):
            fields.setdefault(key, value)
    return fields


def _annotations(note, content):
    source = note["source"]
    body = note["body"]
    rows = []
    parts = note.get("participants") or []
    relation = {
        "Asana": "assigned",
        "Google Drive": "owned",
        "Google Calendar": "scheduled",
        "Taming the Dragon": "mentioned",
    }.get(source)

    def add(name, email, role, quote, location, **data):
        try:
            row = _candidate(note, name, email, role, quote, location, **data)
        except ValueError:
            return
        if row:
            rows.append(row)

    if source == "HubSpot":
        fields = _identity_fields(note)
        name, email = fields.get("Name", note["title"]), fields.get("Email", "")
        detail = "\n".join(
            f"{key}: {fields[key]}"
            for key in ("Name", "Email", "Company", "Role")
            if fields.get(key)
        )
        add(name, email, "identity", detail, "HubSpot contact fields")
        return rows
    if relation:
        structured = {
            "Asana": r"^(?:Status|Due): .+",
            "Google Calendar": r"^(?:Starts|Ends|Location): .+",
            "Taming the Dragon": r"^(?:Status|Project|Due): .+",
        }.get(source)
        quote = (
            "\n".join(re.findall(structured, body, re.MULTILINE)) if structured else ""
        )
        location = {
            "Asana": "Task assignment fields",
            "Google Calendar": "Scheduled attendee fields",
            "Google Drive": "Drive ownership metadata",
            "Taming the Dragon": "Tracked people field",
        }[source]
        when = None
        if source == "Google Calendar" and (
            start := re.search(r"^Starts: (.+)$", body, re.MULTILINE)
        ):
            when = start[1], "Scheduled start"
        for person in parts:
            if isinstance(person, dict) and not person.get("internal"):
                add(
                    person.get("name", ""),
                    person.get("email", ""),
                    relation,
                    quote,
                    location,
                    moment=when,
                )
    if not content or source == "Google Calendar":
        return rows
    if source == "Slack":
        headers = list(SLACK_POST.finditer(body))
        for index, match in enumerate(headers):
            finish = (
                headers[index + 1].start() if index + 1 < len(headers) else len(body)
            )
            name = match["person"].strip()
            if name != "Slack":
                handle = name if re.fullmatch(r"[UW][A-Z0-9]{4,}", name) else ""
                add(
                    name,
                    "",
                    "posted",
                    body[match.start("body") : finish],
                    "Slack message",
                    moment=(match["stamp"], "Message timestamp"),
                    handle=handle,
                )
    if source == "Gmail":
        for part in body.split("\n\n---\n\n"):
            sender = re.search(r"^From: (.+)$", part, re.MULTILINE)
            if sender:
                name, email = _person(sender[1])
                message = part.partition("\n\n")[2]
                match = re.search(r"^Date: (.+)$", part, re.MULTILINE)
                add(
                    name,
                    email,
                    "sent",
                    sender[0] + "\n\n" + message,
                    "Gmail From field and message",
                    moment=(match[1], "Message timestamp") if match else None,
                )
    page = ""
    for number, line in enumerate(body.splitlines(), 1):
        if PAGE.fullmatch(line.strip()):
            page = line.removeprefix("## ")
            continue
        location = f"{page} · line {number}" if page else f"Line {number}"
        if (
            source == "Meeting transcripts"
            and note.get("transcript_available") is not False
        ):
            if (match := SPEAKER.fullmatch(line)) and match[
                "person"
            ].casefold() not in IGNORED_SPEAKERS:
                name, email = _person(match["person"])
                spoken = match["text"]
                add(
                    name,
                    email,
                    "spoken",
                    line,
                    location,
                    responsibility=spoken
                    if ROLE_STATEMENT.search(spoken)
                    and name.casefold() not in {"speaker", "unknown"}
                    else "",
                )
            continue
        if match := ATTRIBUTION.fullmatch(line.strip()):
            label = match["label"].casefold()
            if source in {"Slack", "Gmail"} and label != "mentioned":
                continue
            kind = {
                "reviewed by": "reviewed",
                "mentioned": "mentioned",
                "assigned to": "assigned",
                "owner": "assigned"
                if source in {"Asana", "Taming the Dragon"}
                else "owned",
            }.get(label, "authored")
            name, email = _person(match["person"])
            if source == "Shared journal":
                kind = "mentioned"
            add(name, email, kind, line, location)
        if (
            match := RESPONSIBILITY.fullmatch(line.strip())
        ) and source != "Shared journal":
            name, email = _person(match["person"])
            add(name, email, "stated", line, location, responsibility=match["role"])
    return rows


def candidates(records, providers, query, shared=(), *, wanted=None):
    terms = _terms(query)
    found = []
    for note in records.values():
        if not eligible(note) or note["source"] not in providers:
            continue
        if note["source"] == "Shared journal" and note["id"] not in shared:
            continue
        if note["source"] == "Shared journal":
            note = {**note, "last_synced": note["observed"]}
        content = snapshot(note)["content_available"]
        headline = _terms(note["title"])
        for item in _annotations(note, content):
            if wanted is not None and item["id"] not in wanted:
                continue
            if (
                item["relation"] == "identity"
                and terms
                and not terms.intersection(_terms(item["quote"] + " " + item["name"]))
            ):
                continue
            excerpt = ""
            matched = terms.intersection(
                headline | _terms(item["quote"] + " " + item["name"])
            )
            if (
                terms
                and not matched
                and item["relation"] in {"authored", "reviewed"}
                and content
            ):
                lines = [
                    line.strip()
                    for line in note["body"].splitlines()
                    if terms.intersection(_terms(line))
                ]
                if lines:
                    excerpt = lines[0][:450]
                    matched = terms.intersection(_terms(excerpt))
            if terms and not matched:
                continue
            found.append(
                {
                    **item,
                    "matched": sorted(matched),
                    "context": excerpt,
                    "metadata_only": not content,
                    "source_digest": digest(note["body"]),
                }
            )
    found = list({item["id"]: item for item in found}.values())
    found.sort(
        key=lambda item: (
            item["name"].casefold(),
            item["identity"],
            item["title"].casefold(),
            item["id"],
        )
    )
    return {"contributions": found[:100], "more": len(found) > 100}


def filters(raw):
    if not isinstance(raw, dict):
        raise TypeError("Choose the search topic and available sources.")
    providers = raw.get("providers", [])
    shared = raw.get("shared", [])
    if (
        not isinstance(providers, list)
        or len(providers) > len(SOURCES)
        or any(not isinstance(name, str) or name not in SOURCES for name in providers)
        or not isinstance(shared, list)
        or len(shared) > 10
        or any(not isinstance(key, str) for key in shared)
    ):
        raise ValueError("Choose source types and explicit shared reflections.")
    return (
        list(dict.fromkeys(providers)),
        _text(raw.get("query", ""), "a search topic", 400),
        shared,
    )


def save(fields, previous, allowed):
    if not isinstance(fields, dict):
        raise TypeError("Enter a collaborator profile name and its evidence.")
    name = _text(fields.get("title", ""), "a profile name", 160)
    notes = _text(fields.get("notes", ""), "your identity notes", 3000)
    ids = fields.get("contributions", [])
    if (
        not name
        or not isinstance(ids, list)
        or len(ids) > 85
        or any(not isinstance(key, str) for key in ids)
    ):
        raise ValueError("Name the profile and choose up to 85 contributions.")
    old = {row["id"]: row for row in (previous or {}).get("contributions", [])}
    chosen = []
    for key in dict.fromkeys(ids):
        row = old.get(key) or allowed.get(key)
        if not row:
            raise ValueError(
                "A selected contribution is unavailable. Search its source again."
            )
        chosen.append(row)
    return {
        "title": name,
        "notes": notes,
        "contributions": chosen,
        "merged_into": (previous or {}).get("merged_into"),
        "related": (previous or {}).get("related", []),
    }


def visible(row, records):
    note = records.get(row["source_id"])
    if note is None or (
        row["source"] == "Shared journal"
        and (
            note["title"] != row["title"]
            or digest(note["body"]) != row["source_digest"]
        )
    ):
        return {
            "id": row["id"],
            "source": row["source"],
            "relation": row["relation"],
            "availability": "unavailable",
            "captured": row["captured"],
        }
    return {
        **row,
        "availability": "cached"
        if digest(note["body"]) == row["source_digest"]
        else "updated",
    }


def merge(target, source, source_id, target_id):
    if source.get("merged_into") or target.get("merged_into"):
        raise ValueError("Choose two active profiles.")
    combined = {
        row["id"]: row for row in [*source["contributions"], *target["contributions"]]
    }
    if len(combined) > 85:
        raise ValueError("These profiles exceed the saved contribution limit.")
    related = list(dict.fromkeys([*target["related"], *source["related"], source_id]))
    merged = {**target, "contributions": list(combined.values()), "related": related}
    return merged, {**source, "merged_into": target_id}


def split(source, identities, title):
    name = _text(title, "a new profile name", 160)
    if (
        not name
        or not isinstance(identities, list)
        or any(not isinstance(key, str) for key in identities)
    ):
        raise ValueError("Name the new profile and choose evidence to move.")
    selected = set(identities)
    mine = []
    moved = []
    for row in source["contributions"]:
        (moved if row["id"] in selected else mine).append(row)
    if not moved or len(moved) != len(selected):
        raise ValueError("Choose one or more saved contributions from this profile.")
    return {**source, "contributions": mine}, {
        "title": name,
        "notes": "",
        "contributions": moved,
        "merged_into": None,
        "related": [],
    }
