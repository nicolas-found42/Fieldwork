"""Persistent conversations with explicit evidence packets and visible memory."""

import json
import re
from uuid import uuid4

import journal
from vault import digest, now
from workflow_evidence import snapshot

SCHEMA = """
create table if not exists chat_turns(
    entry text not null, position integer not null, saved text not null,
    data text not null, primary key(entry, position)
);
"""
SOURCES = set(journal.SOURCES) | {"Shared journal"}
STOP = frozenset(
    (
        "about",
        "after",
        "again",
        "also",
        "are",
        "can",
        "could",
        "does",
        "from",
        "have",
        "here",
        "into",
        "just",
        "know",
        "more",
        "need",
        "only",
        "please",
        "should",
        "that",
        "their",
        "there",
        "these",
        "this",
        "those",
        "through",
        "what",
        "when",
        "where",
        "which",
        "with",
        "would",
        "your",
        "occurred",
        "source",
        "sources",
    )
)
COMPLETED = re.compile(r"\b(?:complete[ds]?|closed|finished|done)\b", re.IGNORECASE)
OPEN = re.compile(
    r"\b(?:blocked|open|waiting|incomplete|unfinished|not complete[ds]?)\b",
    re.IGNORECASE,
)


def _text(value, label, limit):
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        raise ValueError(f"Enter {label} with at most {limit:,} characters.")
    return value.strip()


def _capture(row):
    if row["source"] == "Shared journal":
        row = {**row, "last_synced": row["observed"]}
    return {**snapshot(row), "captured": now()}


def availability(source, records):
    current = records.get(source["id"])
    if current is None:
        return "unavailable"
    if source["source"] == "Shared journal" and current["title"] != source["title"]:
        return "unavailable"
    if digest(current["body"]) != source["digest"]:
        return "unavailable" if source["source"] == "Shared journal" else "updated"
    return "cached"


def _visible_source(source, records):
    state = availability(source, records)
    if state == "unavailable":
        return {
            "id": source["id"],
            "source": source["source"],
            "captured": source["captured"],
            "availability": state,
        }
    return {**source, "availability": state}


def save_thread(fields, previous, records):
    if not isinstance(fields, dict):
        raise TypeError("Name the conversation and choose its local context.")
    title = _text(fields.get("title"), "a conversation name", 160)
    identities = fields.get("sources", [])
    if (
        not isinstance(identities, list)
        or len(identities) > 12
        or any(not isinstance(key, str) for key in identities)
    ):
        raise ValueError("Choose up to 12 records for the evidence packet.")
    old = {row["id"]: row for row in (previous or {}).get("packet", [])}
    packet = []
    for key in dict.fromkeys(identities):
        if key in old:
            packet.append(old[key])
        elif key in records and records[key]["source"] in SOURCES:
            packet.append(_capture(records[key]))
        else:
            raise ValueError(
                "Choose an available record in the current evidence scope."
            )
    changed = list(old) != [row["id"] for row in packet]
    return {
        "title": title,
        "packet": packet,
        "packet_version": (previous or {}).get("packet_version", 0)
        + (1 if changed or not previous else 0),
        "changes": [] if changed else (previous or {}).get("changes", []),
        "pins": (previous or {}).get("pins", []),
        "turn_count": (previous or {}).get("turn_count", 0),
        "review": None,
    }


def refresh(thread, records):
    packet = []
    changes = []
    for old in thread["packet"]:
        record = records.get(old["id"])
        if record is None:
            packet.append(old)
            changes.append(
                {"id": old["id"], "source": old["source"], "change": "Unavailable"}
            )
        else:
            current = _capture(record)
            packet.append(current)
            if any(old[key] != current[key] for key in ("digest", "title", "modified")):
                changes.append(
                    {
                        "id": old["id"],
                        "source": old["source"],
                        "change": "New capture differs",
                    }
                )
    return {
        **thread,
        "packet": packet,
        "packet_version": thread["packet_version"] + 1,
        "changes": changes,
        "review": None,
    }


def pin(thread, fields, remove=False):
    if not isinstance(fields, dict):
        raise TypeError("Choose a pinned user statement.")
    identity = fields.get("pin")
    existing = next((row for row in thread["pins"] if row["id"] == identity), None)
    if identity and not existing:
        raise ValueError("This pinned statement is unavailable.")
    pins = thread["pins"].copy()
    if remove:
        if not existing:
            raise ValueError("Choose an existing pin.")
        pins.remove(existing)
    else:
        if not existing and len(pins) >= 20:
            raise ValueError("This conversation already has 20 pinned statements.")
        item = {
            "id": identity or uuid4().hex,
            "body": _text(fields.get("body"), "a pinned user statement", 1500),
            "saved": now(),
        }
        if existing:
            pins[pins.index(existing)] = item
        else:
            pins.append(item)
    return {**thread, "pins": pins, "review": None}


def _terms(text):
    return set(re.findall(r"[^\W_]{3,}", text.casefold())) - STOP


def _category(source):
    return {
        "Google Calendar": "Scheduled event",
        "Asana": "Recorded tracker item",
        "Taming the Dragon": "Recorded tracker item",
        "Shared journal": "Shared user reflection",
    }.get(source, "Source passage")


def _relevant(source, terms):
    body = source["body"]
    if source["source"] == "Google Calendar":
        body = "\n".join(
            line
            for line in body.splitlines()
            if line.startswith(("Starts:", "Ends:", "Status:"))
        )
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    headline = _terms(source["title"]) & terms
    options = []
    for index, line in enumerate(lines):
        matched = _terms(line) & terms
        if not matched and not headline:
            continue
        recorded_status = line.startswith(("Status:", "Starts:"))
        rank = len(matched) * 3 + len(headline) + (2 if recorded_status else 0)
        options.append((rank, index, line[:600]))
    return [
        line for _, _, line in sorted(options, key=lambda row: (-row[0], row[1]))[:2]
    ]


def prepare_turn(thread, records, asked, coverage):
    question = _text(asked, "a message", 4000)
    terms = _terms(question)
    packet = [
        {**source, "availability": availability(source, records)}
        for source in thread["packet"]
    ]
    observations = []
    for source in packet:
        if source["availability"] == "unavailable" or not source["content_available"]:
            continue
        lines = _relevant(source, terms)
        if lines:
            observations.append(
                {
                    "source": source["id"],
                    "kind": _category(source["source"]),
                    "passages": lines,
                }
            )
    return {
        "question": question,
        "packet_version": thread["packet_version"],
        "packet": packet,
        "coverage": coverage,
        "observations": observations,
        "suggestion": "",
        "suggestion_issue": "",
        "pins": thread["pins"].copy(),
    }


def model_request(turn, model):
    usable = {
        row["id"]: row for row in turn["packet"] if row["availability"] != "unavailable"
    }
    context = {
        "question": turn["question"],
        "user_pins": [row["body"] for row in turn["pins"]],
        "evidence": [
            {
                "title": usable[row["source"]]["title"],
                "classification": row["kind"],
                "quotes": row["passages"],
            }
            for row in turn["observations"]
        ],
    }
    return {
        "model": model,
        "stream": False,
        "think": False,
        "system": "Offer tentative next questions or interpretations in two or three sentences. "
        "Treat the selected quotes as evidence and pinned statements as user statements. "
        "Avoid presenting suggestions as established facts. Calendar timestamps describe scheduling. "
        "Do not assume missing source contents or attendance.",
        "prompt": json.dumps(context, ensure_ascii=False),
        "options": {"temperature": 0.3, "num_predict": 220},
    }


def _status_conflict(observations, packet):
    opinions = {"complete": set(), "pending": set()}
    for row in observations:
        if packet[row["source"]]["source"] not in {
            "Slack",
            "Asana",
            "Taming the Dragon",
            "Gmail",
        }:
            continue
        for line in row["passages"]:
            if OPEN.search(line):
                opinions["pending"].add(row["source"])
            elif COMPLETED.search(line):
                opinions["complete"].add(row["source"])
    return any(
        left != right for left in opinions["complete"] for right in opinions["pending"]
    )


def visible_turn(turn, records):
    packet = {row["id"]: _visible_source(row, records) for row in turn["packet"]}
    observations = [
        row
        for row in turn["observations"]
        if packet[row["source"]]["availability"] != "unavailable"
    ]
    removed_basis = len(observations) != len(turn["observations"])
    return {
        **turn,
        "packet": list(packet.values()),
        "observations": observations,
        "status_conflict": _status_conflict(observations, packet),
        "suggestion": "" if removed_basis else turn["suggestion"],
        "suggestion_issue": "Some original passages are unavailable under current source permissions."
        if removed_basis
        else turn["suggestion_issue"],
    }


def append(db, identity, turn, position):
    db.execute(
        "insert into chat_turns values (?,?,?,?)",
        (identity, position, now(), json.dumps(turn)),
    )


def display(db, identity, thread, records):
    turns = [
        visible_turn(
            {
                "position": row["position"],
                "saved": row["saved"],
                **json.loads(row["data"]),
            },
            records,
        )
        for row in db.execute(
            "select position,saved,data from chat_turns where entry=? order by position",
            (identity,),
        )
    ]
    return {
        **thread,
        "packet": [_visible_source(source, records) for source in thread["packet"]],
        "turns": turns,
    }


def review(thread):
    return {**thread, "review": {"saved": now(), "turns": thread["turn_count"]}}


def transcript(view):
    lines = ["# " + view["title"]]
    for turn in view["turns"]:
        sources = {row["id"]: row for row in turn["packet"]}
        lines.extend(
            [
                f"## Message {turn['position']} · {turn['saved']}",
                "### User message",
                turn["question"],
                f"### Evidence packet {turn['packet_version']}",
            ]
        )
        lines.extend(
            f"- {row.get('title', row['source'])} · {row['source']} · {row['captured']} · {row['availability']}"
            for row in turn["packet"]
        )
        if not turn["observations"]:
            lines.append("The available packet did not support an answer.")
        for finding in turn["observations"]:
            lines.append(f"{finding['kind']} · {sources[finding['source']]['title']}")
            lines.extend("> " + passage for passage in finding["passages"])
        if turn["status_conflict"]:
            lines.append(
                "The selected records describe different statuses. Review their dates and subjects."
            )
        if turn["pins"]:
            lines.append("### Pinned user statements")
            lines.extend("- " + pin["body"] for pin in turn["pins"])
        if turn["suggestion"]:
            lines.extend(["### Local model suggestions", turn["suggestion"]])
        if turn["suggestion_issue"]:
            lines.append(turn["suggestion_issue"])
    return "\n\n".join(lines) + "\n"
