"""Build Today's attention list from the locally cached source records."""

import re
from datetime import date, datetime, timedelta
from email.utils import getaddresses, parseaddr
from hashlib import blake2s
from urllib.parse import parse_qs, urlsplit

from judgments import REQUEST, attribution_name, confirmed_task, task_evidence
from outputs import task_items

CALENDAR = "Google Calendar"
TRACKERS = {"Asana", "Taming the Dragon"}
MESSAGES = {"Gmail", "Slack"}
SOURCES = {CALENDAR, *TRACKERS, *MESSAGES}
DONE = {"closed", "complete", "completed", "done", "cancelled", "canceled", "archived"}
AT_RISK = {"blocked", "waiting", "waiting on", "at risk", "stalled"}
URL = re.compile(r'https://[^\s<>()"\]]+')
SLACK_MESSAGE = re.compile(
    r"(?m)^(?P<author>[^\n]+) \((?P<stamp>\d{4}-\d{2}-\d{2}T[^\n]+)\)\n"
)


def _headers(body, labels):
    result = {}
    for line in body.splitlines():
        key, separator, value = line.partition(": ")
        if not separator or key not in labels:
            break
        result.setdefault(key, value)
    return result


def _when(value, tz):
    if not value:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        moment = datetime.fromisoformat(value)
        return moment.astimezone(tz) if moment.tzinfo else None
    except ValueError:
        return None


def _day(moment):
    return moment.date() if isinstance(moment, datetime) else moment


def _due_date(value, tz):
    parsed = _when(value, tz)
    if parsed:
        return _day(parsed)
    match = re.fullmatch(r"[A-Za-z]+\s+\d{1,2},?\s+\d{4}", value)
    if match:
        try:
            return datetime.strptime(value.replace(",", ""), "%B %d %Y").date()
        except ValueError:
            return None
    return None


def _citation(note, passage="", **facts):
    return {
        "id": note["id"],
        "title": note["title"],
        "source": note["source"],
        "synced": note.get("last_synced"),
        "modified": note.get("modified_at"),
        "passage": passage[:800],
        **facts,
    }


def _meeting(note, now):
    values = _headers(note["body"], {"Starts", "Ends", "Organizer", "Location"})
    start = _when(values.get("Starts"), now.tzinfo)
    if (
        not start
        or (isinstance(start, datetime) and start <= now)
        or not now.date() <= _day(start) <= now.date() + timedelta(days=1)
    ):
        return None
    return {
        "id": note["id"],
        "title": note["title"],
        "kind": "meeting",
        "reason": "A meeting is scheduled today."
        if _day(start) == now.date()
        else "A meeting is scheduled tomorrow.",
        "date": start.isoformat(),
        "rank": 0 if _day(start) == now.date() else 3,
        "sources": [_citation(note, note["body"])],
    }


def _tracker(note):
    if note["source"] == "Taming the Dragon" and not note.get(
        "source_id", ""
    ).startswith("tasks/"):
        return None
    labels = {
        "Status",
        "Due",
        "Project",
        "Projects",
        "Owner",
        "Waiting on",
        "Follow-up",
    }
    values = _headers(note["body"], labels)
    owner = values.get("Owner", "")
    if note["source"] == "Asana" and note.get("participants"):
        owner = note["participants"][0].get("name") or note["participants"][0].get(
            "email"
        )
    facts = {key.lower(): values.get(key, "") for key in ("Status", "Due")}
    blocked = facts["status"].casefold() in AT_RISK or bool(values.get("Waiting on"))
    return {
        "id": note["id"],
        "title": note["title"],
        "url": note.get("url", ""),
        "completed": facts["status"].casefold() in DONE,
        "blocked": blocked,
        "evidence": _citation(note, note["body"], owner=owner, **facts),
    }


def _latest_gmail(note):
    messages = re.split(r"\n\n---\n\n(?=From: [^\n]*\nTo: )", note["body"])
    first, _, body = messages[-1].partition("\n\n")
    headers = _headers(first, {"From", "To", "Cc", "Date"})
    sender = parseaddr(headers.get("From", ""))[1].casefold()
    recipients = {
        address.casefold()
        for _, address in getaddresses([headers.get("To", ""), headers.get("Cc", "")])
    }
    own = (
        parse_qs(urlsplit(note.get("url") or "").query)
        .get("authuser", [""])[0]
        .casefold()
    )
    return body, bool(own and sender and sender != own and own in recipients)


def _latest_slack(note):
    matches = list(SLACK_MESSAGE.finditer(note["body"]))
    if not matches:
        return "", False
    return note["body"][matches[-1].end() :], len(matches) == 1


def _request(note, now):
    when = _day(_when(note.get("modified_at"), now.tzinfo))
    if not when or not now.date() - timedelta(days=14) <= when <= now.date():
        return None
    latest, needs_response = (
        _latest_gmail(note) if note["source"] == "Gmail" else _latest_slack(note)
    )
    if not needs_response:
        return None
    for line in latest.splitlines():
        plain = re.sub(r"^(?:<@[\w]+>[:,]?\s*)+", "", line.strip())
        if REQUEST.match(plain) and not plain.casefold().startswith(
            ("let's ", "lets ", "please note", "please see attached")
        ):
            return {
                "id": note["id"],
                "title": note["title"],
                "kind": "request",
                "reason": "The latest incoming Gmail message contains a request."
                if note["source"] == "Gmail"
                else "A request has no reply in the cached Slack thread.",
                "rank": 4,
                "sources": [_citation(note, line)],
            }
    return None


def _key(title):
    return " ".join(re.findall(r"\w+", title.casefold()))


def _slack_speakers(body):
    messages = list(SLACK_MESSAGE.finditer(body))
    attributed, handles = [], {}
    for i, match in enumerate(messages):
        end = messages[i + 1].start() if i + 1 < len(messages) else len(body)
        author = match["author"].strip()
        text = body[match.end() : end].strip()
        if not attribution_name(author):
            encoded = blake2s(author.encode(), digest_size=6).hexdigest()
            alias = (
                "Slack Participant "
                + encoded.translate(
                    str.maketrans("0123456789abcdef", "abcdefghijklmnop")
                ).capitalize()
            )
            handles[alias] = author
            author = alias
        if text:
            attributed.append(f"{author}: {text}")
    return "\n\n".join(attributed) if messages else body, handles


def _commitments(note):
    body, handles = (
        _slack_speakers(note["body"])
        if note["source"] == "Slack"
        else (note["body"], {})
    )
    found = []
    for index, fact in enumerate(task_evidence([{**note, "body": body}])):
        if not (line := confirmed_task(fact)):
            continue
        for task in task_items(line, {note["id"]}, explicit=True):
            owner = task["owner"]
            author = handles.get(owner)
            title = (
                task["title"].replace(owner, "Slack participant")
                if author
                else task["title"]
            )
            found.append(
                {
                    "id": f"{note['id']}/{index}",
                    "title": title,
                    "evidence": _citation(
                        note,
                        fact.text,
                        owner=None if author else owner,
                        due=task["due"],
                        author=author,
                    ),
                }
            )
    return found


def _task_reason(task, now):
    if task["completed"]:
        return 6, "The tracker marks this complete."
    if task["blocked"]:
        return 1, "The tracker records a blocker."
    due = _due_date(task["evidence"]["due"], now.tzinfo)
    if due and due < now.date():
        return 1, "The tracked due date has passed."
    if due == now.date():
        return 2, "The tracker says this is due today."
    if due == now.date() + timedelta(days=1):
        return 3, "The tracker says this is due tomorrow."
    return 5, ""


def _task_item(task, messages, now):
    rank, reason = _task_reason(task, now)
    if not reason and not messages:
        return None
    return {
        "id": task["id"],
        "title": task["title"],
        "kind": "complete" if task["completed"] else "commitment",
        "reason": reason or "A message records a commitment linked to this task.",
        "rank": rank,
        "sources": [task["evidence"], *(message["evidence"] for message in messages)],
        "match": list(dict.fromkeys(message["match"] for message in messages)),
    }


def _matching_task(candidates, cited, observed, tz):
    linked = [task for task in candidates if task["id"] in cited]
    if cited:
        return linked, "Matched by explicit task link"
    owner = _key(observed["owner"] or "")
    due = _due_date(observed["due"] or "", tz)
    matches = [
        task
        for task in candidates
        if owner
        and due
        and _key(task["evidence"]["owner"] or "") == owner
        and _due_date(task["evidence"]["due"], tz) == due
    ]
    return matches, "Matched by action, owner, and due date"


def build(records, now):
    notes = [
        row
        for row in records
        if row["source"] in SOURCES and row.get("authority") == "provider"
    ]
    trackers = {}
    by_url = {}
    same_title = {}
    items = []
    messages = []
    for note in notes:
        source = note["source"]
        if source in TRACKERS and (task := _tracker(note)):
            trackers[task["id"]] = task
            same_title.setdefault(_key(task["title"]), []).append(task)
            if task["url"] and source == "Asana":
                by_url.setdefault(task["url"].rstrip("/"), []).append(task)
        elif source == CALENDAR and (item := _meeting(note, now)):
            items.append(item)
        elif source in MESSAGES:
            messages.append(note)

    linked = {}
    for note in messages:
        cited = {
            task["id"]
            for link in URL.findall(note["body"])
            for task in by_url.get(link.rstrip(".,;:/"), [])
        }
        modified = _day(_when(note.get("modified_at"), now.tzinfo))
        if not cited and (not modified or modified < now.date() - timedelta(days=14)):
            continue
        commitments = _commitments(note)
        for item in commitments:
            candidates = same_title.get(_key(item["title"]), [])
            exact, method = _matching_task(
                candidates, cited, item["evidence"], now.tzinfo
            )
            if len(exact) == 1:
                linked.setdefault(exact[0]["id"], []).append({**item, "match": method})
                continue
            due = _due_date(item["evidence"]["due"] or "", now.tzinfo)
            if (
                len(exact) > 1
                or candidates
                or (due and due <= now.date() + timedelta(days=1))
                or (modified and modified >= now.date() - timedelta(days=7))
            ):
                items.append(
                    {
                        "id": item["id"],
                        "title": item["title"],
                        "kind": "commitment",
                        "reason": "A cached message records a commitment.",
                        "rank": 2 if due and due <= now.date() else 5,
                        "sources": [item["evidence"]],
                        "candidates": [
                            task["evidence"] for task in exact or candidates
                        ],
                    }
                )
        if item := _request(note, now):
            items.append(item)

    for task in trackers.values():
        related = linked.get(task["id"], [])
        item = _task_item(task, related, now)
        if item and (related or not task["completed"]):
            items.append(item)
    return sorted(
        items,
        key=lambda item: (
            item["rank"],
            item.get("date", ""),
            item["title"].casefold(),
            item["id"],
        ),
    )
