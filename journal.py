"""Private reflection entries and explicitly selected local context."""

import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vault import digest, now
from workflow_evidence import snapshot

SOURCES = {
    "Google Calendar": "Scheduled event",
    "Gmail": "Email thread",
    "Google Drive": "Document record",
    "Notion": "Page record",
    "Asana": "Tracked task",
    "Taming the Dragon": "Tracked work",
    "Slack": "Conversation record",
    "Meeting transcripts": "Transcript record",
    "Local folders": "Local document",
}
THEMES = {
    "Handoff friction": (
        r"\bhandoff\b",
        r"\b(?:difficult|friction|blocked|unclear|missed)\b",
    ),
    "Handoffs": (r"\bhandoff|\btransition\b",),
    "Follow-up": (r"\bfollow[ -]?up\b",),
    "Planning": (r"\b(?:plan|planning|milestone|agenda)\b",),
    "Coordination": (r"\b(?:coordination|coordinate|handover)\b",),
}
EXCERPT_LIMIT = 500
SHARING_SCOPES = {"chat", "ideas", "collaborators"}


def _text(value, label, size):
    if not isinstance(value, str) or len(value) > size:
        raise ValueError(f"Enter {label} with at most {size:,} characters.")
    return value


def scope(fields):
    if not isinstance(fields, dict):
        raise TypeError("Choose a journal period and sources.")
    period = fields.get("period")
    if period not in ("day", "week"):
        raise ValueError("Choose a daily or weekly entry.")
    raw_date = _text(fields.get("start"), "an entry date", 10)
    zone = _text(fields.get("zone", "UTC"), "a local time zone", 80)
    try:
        start = date.fromisoformat(raw_date)
        if start.isoformat() != raw_date:
            raise ValueError("Choose a date in YYYY-MM-DD format.")
        if period == "week":
            start + timedelta(days=6)
        ZoneInfo(zone)
    except (OverflowError, ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("Choose a valid entry date and local time zone.") from error
    providers = fields.get("providers", [])
    if (
        not isinstance(providers, list)
        or len(providers) > len(SOURCES)
        or any(
            not isinstance(provider, str) or provider not in SOURCES
            for provider in providers
        )
    ):
        raise ValueError("Choose from the journal sources in this workspace.")
    return {
        "period": period,
        "start": raw_date,
        "zone": zone,
        "providers": list(dict.fromkeys(providers)),
    }


def _timestamp(value, timezone):
    if not isinstance(value, str) or not value:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value), value
        when = datetime.fromisoformat(value)
        if when.tzinfo is None:
            return None
        local = when.astimezone(timezone)
        return local.date(), local.isoformat(timespec="minutes")
    except (ValueError, OverflowError):
        return None


def _track_time(note, timezone):
    source = note["source"]
    body = note["body"]
    if source == "Google Calendar":
        starts = re.findall(r"^Starts:\s*(\S+)\s*$", body, re.MULTILINE)
        parsed = [
            (value, stamp) for value in starts if (stamp := _timestamp(value, timezone))
        ]
        if parsed:
            return (
                parsed[0][1],
                "Scheduled start",
                list(dict.fromkeys(value for value, _ in parsed)),
            )
    if (
        source in {"Asana", "Taming the Dragon"}
        and (match := re.search(r"^Due:\s*(\S+)\s*$", body, re.MULTILINE))
        and (stamp := _timestamp(match[1], timezone))
    ):
        return stamp, "Recorded due date", []
    for key, reason in (
        ("modified_at", "Source modification"),
        ("updated_at", "Source update"),
        ("last_synced", "Last observed locally"),
    ):
        if stamp := _timestamp(note.get(key), timezone):
            return stamp, reason, []
    return None, "Time unavailable", []


def timeline(filters, records):
    timezone = ZoneInfo(filters["zone"])
    first = date.fromisoformat(filters["start"])
    span = 7 if filters["period"] == "week" else 1
    rows = []
    undated = {}
    for note in records.values():
        if note["source"] not in filters["providers"]:
            continue
        stamp, reason, conflicts = _track_time(note, timezone)
        if stamp is None:
            undated[note["source"]] = undated.get(note["source"], 0) + 1
            continue
        when, local = stamp
        if not 0 <= (when - first).days < span:
            continue
        capture = snapshot(note)
        rows.append(
            {
                **{key: value for key, value in capture.items() if key != "body"},
                "label": SOURCES[note["source"]],
                "day": when.isoformat(),
                "timestamp": local,
                "time_basis": reason,
                "conflicts": conflicts if len(conflicts) > 1 else [],
                "excerpt": note["body"][:EXCERPT_LIMIT]
                if capture["content_available"]
                else "",
            }
        )
    rows.sort(
        key=lambda row: (row["timestamp"], row["source"], row["title"], row["id"])
    )
    return {"timeline": rows[:100], "more": len(rows) > 100, "undated": undated}


def _permissions_key(entry):
    return digest(entry["title"] + "\0" + entry["prose"])


def normalize(fields, previous, records):
    filters = scope(fields)
    title = _text(fields.get("title"), "an entry name", 160).strip()
    if not title:
        raise ValueError("Enter a journal entry name.")
    prose = _text(fields.get("prose", ""), "a reflection", 16000)
    selected = fields.get("included", [])
    if not isinstance(selected, list) or len(selected) > 20:
        raise ValueError("Choose up to 20 timeline items.")
    prior = {row["id"]: row for row in (previous or {}).get("included", [])}
    candidates = {row["id"]: row for row in timeline(filters, records)["timeline"]}
    included = {}
    first = date.fromisoformat(filters["start"])
    span = 7 if filters["period"] == "week" else 1
    for selection in selected:
        if not isinstance(selection, dict) or not isinstance(selection.get("id"), str):
            raise TypeError("Choose an item from the current evidence timeline.")
        key = selection["id"]
        old = prior.get(key)
        if old and (
            old["source"] not in filters["providers"]
            or not 0 <= (date.fromisoformat(old["day"]) - first).days < span
        ):
            old = None
        row = old or candidates.get(key)
        if not row:
            raise ValueError(
                "A selected record is outside the current timeline. Refresh and choose its evidence again."
            )
        annotation = _text(
            selection.get("annotation", ""), "an evidence annotation", 900
        )
        included[key] = {**row, "annotation": annotation}
    result = {
        **filters,
        "title": title,
        "prose": prose,
        "included": list(included.values()),
        "approved_themes": [
            tag
            for tag in (previous or {}).get("approved_themes", [])
            if all(key in included for key in tag["basis"])
        ],
        "sharing": "",
        "review": None,
    }
    if previous and previous["sharing"] == _permissions_key(result):
        result["sharing"] = previous["sharing"]
    result["secondary_sharing"] = {
        key: consent
        for key, consent in (previous or {}).get("secondary_sharing", {}).items()
        if consent == _permissions_key(result)
    }
    if previous and all(
        result[key] == previous[key]
        for key in result
        if key not in {"sharing", "secondary_sharing", "review"}
    ):
        result["review"] = previous["review"]
    return result


def using(entry, records):
    included = []
    for item in entry["included"]:
        note = records.get(item["id"])
        if note is None:
            included.append(
                {
                    "id": item["id"],
                    "source": item["source"],
                    "availability": "unavailable",
                    "annotation": item["annotation"],
                    "timestamp": item["timestamp"],
                }
            )
        else:
            included.append(
                {
                    **item,
                    "availability": "updated"
                    if digest(note["body"]) != item["digest"]
                    else "cached",
                }
            )
    return included


def refresh(entry, records):
    current = {row["id"]: row for row in timeline(entry, records)["timeline"]}
    included = [
        {**current[row["id"]], "annotation": row["annotation"]}
        if row["id"] in current
        else row
        for row in entry["included"]
    ]
    return {**entry, "included": included, "review": None}


def suggestions(entry, records):
    patterns = [
        (label, [re.compile(term, re.IGNORECASE) for term in tests])
        for label, tests in THEMES.items()
    ]
    available = [
        row
        for row in using(entry, records)
        if row.get("content_available") and row["availability"] == "cached"
    ]
    proposed = []
    for label, tests in patterns:
        basis = [
            row["id"]
            for row in available
            if all(
                expression.search(row["title"] + "\n" + row["excerpt"])
                for expression in tests
            )
        ]
        if basis and (
            label != "Handoffs"
            or not any(item["label"] == "Handoff friction" for item in proposed)
        ):
            proposed.append(
                {
                    "label": label,
                    "basis": basis,
                    "prompt": f"What would you keep or change about {label.lower()}?",
                }
            )
    return proposed


def approve_theme(entry, label, records):
    candidate = next(
        (item for item in suggestions(entry, records) if item["label"] == label), None
    )
    if candidate is None:
        raise ValueError("Choose a current theme proposal based on included evidence.")
    approved = [item for item in entry["approved_themes"] if item["label"] != label]
    return {**entry, "approved_themes": [*approved, candidate], "review": None}


def share(entry, allowed, scope="chat"):
    if type(allowed) is not bool or allowed and not entry["prose"].strip():
        raise ValueError(
            "Save a reflection before enabling its use in another workflow."
        )
    if scope not in SHARING_SCOPES:
        raise ValueError("Choose where the saved reflection may be selected.")
    if scope == "chat":
        return {**entry, "sharing": _permissions_key(entry) if allowed else ""}
    secondary = entry.get("secondary_sharing", {}).copy()
    if allowed:
        secondary[scope] = _permissions_key(entry)
    else:
        secondary.pop(scope, None)
    return {**entry, "secondary_sharing": secondary}


def sharing_grants(entry):
    if not entry:
        return set()
    consent = {**entry.get("secondary_sharing", {}), "chat": entry["sharing"]}
    key = _permissions_key(entry)
    return {scope for scope in SHARING_SCOPES if consent.get(scope) == key}


def shared_records(db, scope="chat"):
    if scope not in SHARING_SCOPES:
        raise ValueError("Choose a journal sharing scope.")
    path = "$.sharing" if scope == "chat" else f"$.secondary_sharing.{scope}"
    result = {}
    for row in db.execute(
        """select e.id,v.saved,v.data from workflow_entries e
           join workflow_versions v on v.entry=e.id and v.revision=e.revision
           where e.kind='journal' and coalesce(json_extract(v.data,?),'')!=''""",
        (path,),
    ):
        entry = json.loads(row["data"])
        if scope not in sharing_grants(entry):
            continue
        identity = "journal-" + row["id"]
        result[identity] = {
            "id": identity,
            "title": entry["title"],
            "body": entry["prose"],
            "source": "Shared journal",
            "observed": row["saved"],
        }
    return result


def review(entry, include_evidence):
    if type(include_evidence) is not bool:
        raise ValueError("Choose whether to include evidence in the local export.")
    return {**entry, "review": {"checked": now(), "include_evidence": include_evidence}}


def export(entry, records):
    if not entry["review"]:
        raise ValueError(
            "Review this journal revision and choose its export contents first."
        )
    lines = [
        "# " + entry["title"],
        f"{entry['start']} · {entry['period'].title()} · {entry['zone']}",
        "## Reflection",
        entry["prose"],
    ]
    if entry["approved_themes"]:
        lines.extend(
            [
                "## Accepted themes",
                *[f"- {item['label']}" for item in entry["approved_themes"]],
            ]
        )
    if entry["review"]["include_evidence"]:
        lines.append("## Included evidence")
        for row in using(entry, records):
            lines.append(f"### {row.get('title') or row['source']}")
            lines.append(
                f"{row['source']} · {row['timestamp']} · {row.get('label') or 'Unavailable evidence'}"
            )
            if row.get("excerpt"):
                lines.append(
                    "\n".join("> " + line for line in row["excerpt"].splitlines())
                )
            if row["annotation"]:
                lines.append("Your annotation\n\n" + row["annotation"])
    return "\n\n".join(lines) + "\n"
