"""Trip confirmations, local time checks, and offline arrival packs."""

import io
import json
import re
import zipfile
from datetime import UTC, date, datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import workflow_files
from vault import digest, now
from workflow_evidence import snapshot

SOURCES = {"Gmail", "Google Drive", "Local folders", "Notion"}
FLIGHT = {
    "flight": "Flight number",
    "origin": "Departure airport",
    "destination": "Arrival airport",
    "departure_date": "Departure date",
    "departure_time": "Departure time",
    "departure_zone": "Departure zone",
    "arrival_date": "Arrival date",
    "arrival_time": "Arrival time",
    "arrival_zone": "Arrival zone",
    "confirmation": "Confirmation number",
}
HOTEL = {
    "hotel": "Hotel",
    "address": "Address",
    "checkin_date": "Check-in date",
    "checkin_time": "Check-in time",
    "checkin_zone": "Check-in zone",
    "checkout_date": "Check-out date",
    "checkout_time": "Check-out time",
    "checkout_zone": "Check-out zone",
    "instructions": "Check-in instructions",
    "confirmation": "Confirmation number",
}
FIELDS = {"flight": FLIGHT, "hotel": HOTEL}
ALIASES = {
    "flight": "flight",
    "flight number": "flight",
    "airline flight": "flight",
    "from": "origin",
    "departure airport": "origin",
    "origin": "origin",
    "to": "destination",
    "arrival airport": "destination",
    "destination": "destination",
    "hotel": "hotel",
    "property": "hotel",
    "property name": "hotel",
    "hotel name": "hotel",
    "address": "address",
    "hotel address": "address",
    "property address": "address",
    "confirmation": "confirmation",
    "confirmation number": "confirmation",
    "confirmation id": "confirmation",
    "booking reference": "confirmation",
    "check-in instructions": "instructions",
    "checkin instructions": "instructions",
    **{
        label.casefold(): key
        for section in FIELDS.values()
        for key, label in section.items()
    },
}
TIMES = {
    "departure": "departure",
    "departs": "departure",
    "arrival": "arrival",
    "arrives": "arrival",
    "check-in": "checkin",
    "checkin": "checkin",
    "check-out": "checkout",
    "checkout": "checkout",
}
for label, stem in TIMES.items():
    for tail, field in (
        ("date", "date"),
        ("time", "time"),
        ("zone", "zone"),
        ("time zone", "zone"),
        ("timezone", "zone"),
    ):
        ALIASES[f"{label} {tail}"] = f"{stem}_{field}"
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
LOCAL_TIME = re.compile(r"\d{1,2}:\d{2}(?: ?[AP]M)?", re.IGNORECASE)
COMBINED = re.compile(
    r"(?P<date>.+?)(?:T|\s+)(?P<time>\d{1,2}:\d{2}(?: ?[AP]M\b)?)(?P<zone>.*)",
    re.IGNORECASE,
)
OFFSET = re.compile(r"(?P<sign>[+-])(?P<hours>\d{2}):(?P<minutes>\d{2})")
FLIGHT_LINE = re.compile(r"^flight\s+([A-Z0-9]{2,3}\s?\d{1,5})\s*$", re.IGNORECASE)


def _zone(value):
    if value in {"UTC", "GMT", "Z"}:
        return UTC
    if match := OFFSET.fullmatch(value.removeprefix("UTC")):
        hours, minutes = int(match["hours"]), int(match["minutes"])
        if hours <= 14 and minutes < 60 and (hours < 14 or not minutes):
            sign = -1 if match["sign"] == "-" else 1
            return timezone(sign * timedelta(hours=hours, minutes=minutes))
        return None
    if "/" in value and not value.startswith(("/", "posix/", "right/")):
        try:
            return ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            return None
    return None


def _value(key, raw):
    value = raw.strip()
    if not value:
        return ""
    try:
        if key.endswith("_date"):
            return (
                date.fromisoformat(value).isoformat()
                if ISO_DATE.fullmatch(value)
                else ""
            )
        if key.endswith("_time"):
            if not LOCAL_TIME.fullmatch(value):
                return ""
            if value.upper().endswith(("AM", "PM")):
                return datetime.strptime(
                    value.upper().replace(" ", ""), "%I:%M%p"
                ).strftime("%H:%M")
            hour, minute = map(int, value.split(":"))
            return time(hour, minute).isoformat(timespec="minutes")
        if key.endswith("_zone"):
            return value if _zone(value) else ""
    except ValueError:
        return ""
    return value


def _field(value="", origin="unresolved", candidates=None):
    return {"value": value, "origin": origin, "candidates": candidates or []}


def _new_entry(kind, identity=None, source=""):
    return {
        "id": identity or uuid4().hex,
        "kind": kind,
        "source": source,
        "fields": {key: _field() for key in FIELDS[kind]},
    }


def _reconcile_fields(entry):
    fields = {}
    for key, field in entry["fields"].items():
        candidates = field["candidates"]
        values = {_value(key, row["raw"]) for row in candidates}
        resolved = len(values) == 1 and "" not in values
        fields[key] = _field(
            next(iter(values)) if resolved else "",
            "source" if resolved else "unresolved",
            candidates,
        )
    return {**entry, "fields": fields}


def parse_confirmation(source):
    """Recognize labeled flight and hotel confirmations with bounded source excerpts."""
    entries = []
    current = None
    section = source["title"]

    def start(kind):
        identity = digest(f"{source['id']}/{len(entries)}")[:24]
        entry = _new_entry(kind, identity, source["id"])
        entries.append(entry)
        return entry

    def add(key, raw, line, index):
        if current and key in current["fields"] and raw.strip():
            current["fields"][key]["candidates"].append(
                {
                    "raw": raw.strip()[:400],
                    "excerpt": line[:400],
                    "location": f"{section} · line {index}",
                }
            )

    for index, line in enumerate(source["body"].splitlines(), 1):
        text = line.strip().lstrip("-• ").strip()
        if text.startswith("## Page "):
            section = text.removeprefix("## ")
            continue
        if match := FLIGHT_LINE.fullmatch(text):
            current = start("flight")
            add("flight", match[1], line, index)
            continue
        key, separator, raw = text.partition(":")
        if not separator:
            continue
        label = key.strip().casefold()
        kind = ALIASES.get(label)
        if label == "type" and raw.strip().lower() in FIELDS:
            current = start(raw.strip().lower())
        elif kind in {"flight", "hotel"}:
            if (
                not current
                or current["kind"] != kind
                or current["fields"][kind]["candidates"]
            ):
                current = start(kind)
            add(kind, raw, line, index)
        elif label in TIMES and (match := COMBINED.fullmatch(raw.strip())):
            for field in ("date", "time", "zone"):
                add(f"{TIMES[label]}_{field}", match[field], line, index)
        elif (
            current
            and current["kind"] == "hotel"
            and label in {"time zone", "timezone", "local time zone"}
        ):
            add("checkin_zone", raw, line, index)
            add("checkout_zone", raw, line, index)
        elif kind:
            add(kind, raw, line, index)
    return [
        _reconcile_fields(entry)
        for entry in entries[:30]
        if any(field["candidates"] for field in entry["fields"].values())
    ]


def note_capture(note):
    item = snapshot(note)
    return {**item, "kind": "vault", "captured": now(), "extraction_issue": ""}


def file_capture(name, content):
    item = workflow_files.capture(name, content)
    return {
        "id": item["id"],
        "title": item["name"],
        "source": "Uploaded file",
        "kind": "file",
        "captured": now(),
        "observed": None,
        "digest": item["digest"],
        "body": item["extracted"],
        "size": item["size"],
        "extraction_issue": item["extraction_issue"],
    }


def attach(packet, source):
    if len(packet["sources"]) >= 18:
        raise ValueError("A trip can hold up to 18 confirmations.")
    if (
        sum(row.get("size", 0) for row in packet["sources"]) + source.get("size", 0)
        > workflow_files.MAX_TOTAL
    ):
        raise ValueError("A trip can hold up to 32 MB of uploaded documents.")
    entries = parse_confirmation(source)
    if len(packet["entries"]) + len(entries) > 60:
        raise ValueError("A trip can hold up to 60 itinerary entries.")
    return {
        **packet,
        "sources": [*packet["sources"], source],
        "entries": [*packet["entries"], *entries],
        "prepared": "",
        "checked": "",
    }


def normalize(fields, previous=None, unavailable=()):
    if not isinstance(fields, dict):
        raise TypeError("Enter the trip details.")
    title = fields.get("title", "")
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError("Enter a trip name of at most 160 characters.")
    changes = fields.get("entries", [])
    originals = (previous or {}).get("entries", [])
    updates = {row["id"]: row for row in originals}
    if not isinstance(changes, list) or len(changes) != len(originals):
        raise ValueError("Open the latest itinerary before saving.")
    entries = []
    for change in changes:
        if not isinstance(change, dict):
            raise TypeError("Enter the itinerary fields for each booking.")
        original = updates.pop(change.get("id"), None)
        inputs = change.get("fields")
        if (
            original is None
            or not isinstance(inputs, dict)
            or inputs.keys() != original["fields"].keys()
        ):
            raise ValueError("Keep each itinerary entry once and supply its fields.")
        data = {}
        for key, old in original["fields"].items():
            raw = inputs[key]
            if not isinstance(raw, str) or len(raw) > 400:
                raise ValueError("Enter itinerary fields of at most 400 characters.")
            value = _value(key, raw)
            if not value and raw.strip():
                raise ValueError(
                    f"Enter an explicit value for {FIELDS[original['kind']][key]} or leave it unresolved."
                )
            if (
                not value
                and old["origin"] == "source"
                and original["source"] in unavailable
            ):
                data[key] = old
                continue
            data[key] = (
                old
                if value == old["value"]
                else _field(value, "user" if value else "unresolved", old["candidates"])
            )
        entries.append({**original, "fields": data})
    result = {
        "title": title.strip(),
        "entries": entries,
        "sources": (previous or {}).get("sources", []),
        "checked": (previous or {}).get("checked", ""),
        "prepared": "",
    }
    if previous and all(
        result[key] == previous[key] for key in result if key != "prepared"
    ):
        result["prepared"] = previous["prepared"]
    return result


def manual(packet, kind):
    if kind not in FIELDS or len(packet["entries"]) >= 60:
        raise ValueError(
            "Choose a flight or hotel for a trip with space for another entry."
        )
    return {**packet, "entries": [*packet["entries"], _new_entry(kind)], "prepared": ""}


def _moment(fields, stem):
    day, clock, zone = (
        fields[stem + "_" + part]["value"] for part in ("date", "time", "zone")
    )
    if not (day and clock and zone):
        return "Date, time, or local zone unresolved", None
    tz = _zone(zone)
    if not tz:
        return "Local zone unavailable", None
    naive = datetime.fromisoformat(f"{day}T{clock}")
    candidates = {
        aware.astimezone(UTC)
        for fold in (0, 1)
        if (aware := naive.replace(tzinfo=tz, fold=fold))
        .astimezone(UTC)
        .astimezone(tz)
        .replace(tzinfo=None)
        == naive
    }
    if len(candidates) != 1:
        return (
            "Local time ambiguous at a zone transition"
            if candidates
            else "Local time does not occur in this zone",
            None,
        )
    return "", candidates.pop()


def _entry_view(entry, unavailable):
    fields = entry["fields"]
    if entry["source"] in unavailable:
        fields = {
            key: _field(row["value"], "user") if row["origin"] == "user" else _field()
            for key, row in fields.items()
        }
    stems = (
        ("departure", "arrival")
        if entry["kind"] == "flight"
        else ("checkin", "checkout")
    )
    (first, start), (second, end) = (_moment(fields, stem) for stem in stems)
    warnings = {
        stem: message
        for stem, message in zip(stems, (first, second), strict=True)
        if message
    }
    if start and end and end <= start:
        warnings[stems[1]] = "The ending time is at or before the starting time."
    return {**entry, "fields": fields, "warnings": warnings}


def display(packet, records, file_available):
    docs = []
    unavailable = set()
    for source in packet["sources"]:
        if source["kind"] == "file":
            state = "cached" if file_available(source["digest"]) else "unavailable"
        elif (record := records.get(source["id"])) is None or not source[
            "content_available"
        ]:
            state = "unavailable"
        else:
            state = (
                "cached" if digest(record["body"]) == source["digest"] else "updated"
            )
        if state == "unavailable":
            unavailable.add(source["id"])
            docs.append(
                {key: source[key] for key in ("id", "kind", "source", "captured")}
                | {"availability": state}
            )
        else:
            docs.append({**source, "availability": state})
    entries = [_entry_view(entry, unavailable) for entry in packet["entries"]]
    return {
        **packet,
        "sources": docs,
        "entries": entries,
        "ready": bool(packet["prepared"]) and not unavailable,
        "issues": ["A selected confirmation is unavailable in the current workspace."]
        if unavailable
        else [],
    }


def arrival_lines(view):
    def field(key):
        return values[key]["value"] or "Unresolved"

    lines = [
        f"# Arrival brief · {view['title']}",
        "",
        "Times and details come from the captured confirmations and user entries.",
    ]
    for entry in view["entries"]:
        values = entry["fields"]
        if entry["kind"] == "flight":
            lines.extend(
                [
                    "",
                    f"Flight {field('flight')} · {field('destination')}",
                    f"Arrival {field('arrival_date')} · {field('arrival_time')} · {field('arrival_zone')}",
                    f"Confirmation {field('confirmation')}",
                ]
            )
        else:
            lines.extend(
                [
                    "",
                    f"Hotel {field('hotel')} · {field('address')}",
                    f"Check-in {field('checkin_date')} · {field('checkin_time')} · {field('checkin_zone')}",
                    f"Instructions {field('instructions')}",
                    f"Confirmation {field('confirmation')}",
                ]
            )
        lines.extend(entry["warnings"].values())
    if not view["entries"]:
        lines.append("No itinerary entries recorded yet.")
    return "\n".join(lines)


def archive(view, get_blob):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("arrival-brief.txt", arrival_lines(view))
        manifest = {**view, "document_paths": {}}
        for index, source in enumerate(view["sources"], 1):
            if source["availability"] == "unavailable":
                continue
            if source["kind"] == "file":
                name = workflow_files.safe_filename(source["title"])
                key = f"documents/{index:02d}-{name}"
                bundle.writestr(key, get_blob(source["digest"]))
            else:
                key = f"documents/{index:02d}-vault-snapshot.txt"
                bundle.writestr(key, source["body"])
            manifest["document_paths"][source["id"]] = key
        bundle.writestr(
            "itinerary.json", json.dumps(manifest, ensure_ascii=False, indent=2)
        )
    return output.getvalue()
