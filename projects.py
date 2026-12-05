"""Project tracker snapshots, source associations, and weekly draft evidence."""

import re
from datetime import date

from judgments import transcript_text
from vault import digest
from workflow_evidence import snapshot

ASANA = "Asana"
DRAGON = "Taming the Dragon"
SUPPORT = {"Slack", "Meeting transcripts", "Google Drive", "Notion", "Local folders"}
SCHEMA = """
create table if not exists project_workspaces(
    project text primary key, entry text not null unique
);
"""
DONE = {"done", "complete", "completed", "closed", "archived", "cancelled"}
BLOCKED = {"blocked", "waiting", "at risk", "waiting on", "stalled"}
DATE_LINE = re.compile(
    r"^(?:Milestone:\s*)?(?P<title>[^|:\n]{2,160}?)"
    r"(?:\s*\|\s*(?:Due|Date):\s*|\s+(?:is )?due(?: on)?\s+)"
    r"(?P<date>\d{4}-\d{2}-\d{2})(?:[.!])?$",
    re.IGNORECASE,
)
EXPLANATION = re.compile(
    r"\b(?:blocked|waiting on|depends on|cannot proceed|risk)\b", re.IGNORECASE
)


def _fields(record):
    values = {}
    labels = {"Status", "Due", "Project", "Projects", "Owner", "Waiting on"}
    for line in record["body"].splitlines():
        key, separator, value = line.partition(": ")
        if key in {"Notes", "Context", "Steps"}:
            break
        if separator and key in labels:
            values.setdefault(key, value)
    return values


def _provider_id(record):
    return record.get("source_connection_id", ""), record.get("source_id", record["id"])


def catalog(records, asana_names):
    result = {
        "asana-" + identity: {
            "id": "asana-" + identity,
            "source": ASANA,
            "title": title or f"Asana project {identity}",
            "provider_id": identity,
        }
        for identity, title in asana_names.items()
    }
    for note in records.values():
        if note["source"] == ASANA:
            for membership in note.get("asana_projects", []):
                identity = membership["id"]
                result.setdefault(
                    "asana-" + identity,
                    {
                        "id": "asana-" + identity,
                        "source": ASANA,
                        "title": membership["name"] or f"Asana project {identity}",
                        "provider_id": identity,
                    },
                )
        elif note["source"] == DRAGON and note.get("source_id", "").startswith(
            "projects/"
        ):
            result[note["id"]] = {
                "id": note["id"],
                "source": DRAGON,
                "title": note["title"],
                "provider_id": note["source_id"],
                "note": note["id"],
            }
    return result


def read_catalog(records, sources, adapters):
    asana = next((row for row in sources if row["name"] == ASANA), {})
    cursor = asana.get("cursor") or {}
    state = cursor.get("state") or {}
    adapter = next((item for item in adapters if item.name == ASANA), None)
    if callable(getattr(adapter, "epoch", None)) and (
        cursor.get("epoch") != adapter.epoch()
        or cursor.get("scope") != adapter.retry_context()
    ):
        return catalog(
            {key: row for key, row in records.items() if row["source"] != ASANA}, {}
        )
    names = (
        state.get("project_names")
        if asana.get("status") in {"connected", "error", "simulated"}
        else None
    )
    return catalog(records, names or {})


def _date(value):
    if not value:
        return ""
    # Tracker timestamps may include a local offset; keep the recorded date.
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return ""


def _key(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def _citation(note):
    return {
        "id": note["id"],
        "title": note["title"],
        "source": note["source"],
        "observed": note.get("last_synced"),
        "modified": note.get("modified_at"),
    }


def _task(note, indexed):
    values = _fields(note)
    connection, _ = _provider_id(note)
    status = values.get("Status", "")
    owner = values.get("Owner", "")
    if note["source"] == ASANA and note.get("participants"):
        identity = note["participants"][0]
        owner = identity.get("name") or identity.get("email", "")
    deps = []
    missing = []
    for key in note.get("asana_dependencies", []):
        dep = indexed.get((connection, key))
        if dep:
            state = _fields(dep).get("Status", "")
            deps.append({**_citation(dep), "status": state})
        else:
            missing.append(key)
    pending = [
        dep for dep in deps if dep["status"] and dep["status"].casefold() not in DONE
    ]
    reason = values.get("Waiting on", "")
    if status.casefold() in DONE:
        condition = "Complete"
    elif status.casefold() in BLOCKED or reason or pending:
        condition = "Blocked"
    elif missing or any(not dep["status"] for dep in deps):
        condition = "Dependency status unknown"
    else:
        condition = status or "Unknown"
    return {
        **_citation(note),
        "recorded_status": status,
        "status": condition,
        "owner": owner,
        "due": values.get("Due", ""),
        "waiting": reason,
        "dependencies": deps,
        "missing_dependencies": missing,
        "milestone": bool(note.get("asana_milestone")),
    }


def members(project, records, all_projects):
    source = project["source"]
    if source == ASANA:
        indexed = {
            _provider_id(note): note
            for note in records.values()
            if note["source"] == ASANA
        }
        matches = [
            note
            for note in indexed.values()
            if any(
                item["id"] == project["provider_id"]
                for item in note.get("asana_projects", [])
            )
        ]
        return [_task(note, indexed) for note in matches], ""
    count = sum(
        item["source"] == DRAGON and item["title"] == project["title"]
        for item in all_projects.values()
    )
    if count > 1:
        return (
            [],
            "More than one cached Dragon project has this name. Task associations are unresolved.",
        )
    connection = (
        _provider_id(records[project["note"]])[0]
        if project.get("note") in records
        else ""
    )
    matches = [
        note
        for note in records.values()
        if note["source"] == DRAGON
        and note.get("source_id", "").startswith("tasks/")
        and _provider_id(note)[0] == connection
        and _fields(note).get("Project") == project["title"]
    ]
    return [_task(note, {}) for note in matches], ""


def related_sources(saved, records):
    visible = []
    for item in (saved or {}).get("related", []):
        current = records.get(item["id"])
        if not current:
            visible.append(
                {
                    "id": item["id"],
                    "source": item["source"],
                    "availability": "unavailable",
                }
            )
        else:
            visible.append(
                {
                    **{
                        key: value
                        for key, value in item.items()
                        if key not in {"body", "digest"}
                    },
                    "availability": "cached"
                    if digest(current["body"]) == item["digest"]
                    else "updated",
                }
            )
    return visible


def _context(tasks, notes):
    milestones = {}
    for task in tasks:
        if task["milestone"]:
            milestones[task["id"]] = {
                "title": task["title"],
                "status": task["status"],
                "sources": [
                    {**task, "entry_date": _date(task["due"]), "role": "Tracker"}
                ],
            }
    for note in notes:
        body = note["body"]
        if note["source"] == "Meeting transcripts":
            body = (
                transcript_text(body)
                if note.get("transcript_available") is not False
                else ""
            )
        for line in body.splitlines():
            clean = line.strip().lstrip("-* ").strip()
            if match := DATE_LINE.fullmatch(clean):
                when = _date(match["date"])
                if when:
                    candidates = [
                        milestone
                        for milestone in milestones.values()
                        if _key(milestone["title"]) == _key(match["title"])
                    ]
                    if len(candidates) == 1:
                        candidates[0]["sources"].append(
                            {
                                **_citation(note),
                                "entry_date": when,
                                "role": "Plan",
                                "excerpt": line,
                            }
                        )
            if EXPLANATION.search(clean):
                folded = clean.casefold()
                for task in tasks:
                    subject = task["title"].casefold()
                    if len(subject) > 4 and subject in folded:
                        task.setdefault("explanations", []).append(
                            {**_citation(note), "excerpt": clean}
                        )
    for item in milestones.values():
        item["conflict"] = (
            len(
                {
                    source["entry_date"]
                    for source in item["sources"]
                    if source["entry_date"]
                }
            )
            > 1
        )
    return list(milestones.values())


def _task_state(tasks, milestones):
    state = {
        row["id"]: {
            "title": row["title"],
            "status": row["status"],
            "owner": row["owner"],
            "due": row["due"],
            "dependencies": {
                item["id"]: item["status"] for item in row["dependencies"]
            },
            "missing_dependencies": sorted(row["missing_dependencies"]),
            "explanations": [
                {"source": item["id"], "excerpt": item["excerpt"]}
                for item in row.get("explanations", [])
            ],
        }
        for row in tasks
    }
    for item in milestones:
        tracker = item["sources"][0]
        if tracker["id"] in state:
            state[tracker["id"]]["milestone_dates"] = [
                {"source": note["id"], "date": note["entry_date"]}
                for note in item["sources"]
            ]
    return state


def summarize(project, saved, records, all_projects):
    tasks, issue = members(project, records, all_projects)
    related = related_sources(saved, records)
    current_notes = [
        records[item["id"]]
        for item in related
        if item["availability"] == "cached" and item["content_available"]
    ]
    root = records.get(project.get("note"))
    if root and _fields(root).get("Due"):
        tasks.append({**_task(root, {}), "milestone": True})
    tasks.sort(
        key=lambda item: (
            item["status"] != "Blocked",
            item["status"] == "Complete",
            item["due"] or "~",
            item["title"].casefold(),
            item["id"],
        )
    )
    milestones = _context(tasks, current_notes)
    state = _task_state(tasks, milestones)
    baseline = (saved or {}).get("update_baseline")
    if baseline:
        before = baseline["tasks"]
        changes = [
            {"id": key, "title": row["title"], "kind": "New in the tracker snapshot"}
            if key not in before
            else {
                "id": key,
                "title": row["title"],
                "kind": "Changed",
                "fields": [
                    field
                    for field, value in row.items()
                    if value != before[key].get(field)
                ],
            }
            for key, row in state.items()
            if before.get(key) != row
        ]
        changes.extend(
            {
                "id": key,
                "title": row["title"],
                "kind": "No longer available in the cache",
            }
            for key, row in before.items()
            if key not in state
        )
    else:
        changes = []
    return {
        "project": project,
        "tasks": tasks,
        "milestones": milestones,
        "related": related,
        "issue": issue,
        "changes": changes,
        "baseline_at": baseline["at"] if baseline else None,
        "state": state,
    }


def normalize(project, fields, records, previous):
    if not isinstance(fields, dict):
        raise TypeError("Choose project evidence before saving.")
    selected = fields.get("related", [])
    notes = fields.get("notes", "")
    if (
        not isinstance(selected, list)
        or len(selected) > 12
        or any(not isinstance(key, str) for key in selected)
        or not isinstance(notes, str)
        or len(notes) > 8000
    ):
        raise ValueError(
            "Choose up to 12 related records and enter notes of at most 8,000 characters."
        )
    prior = {row["id"]: row for row in (previous or {}).get("related", [])}
    related = []
    for key in dict.fromkeys(selected):
        if key in prior and fields.get("refresh") is not True:
            related.append(prior[key])
            continue
        note = records.get(key)
        if not note or note["source"] not in SUPPORT:
            raise ValueError(
                "Choose an available conversation, transcript, plan, or local reference."
            )
        related.append(snapshot(note))
    return {
        "title": project["title"],
        "project": project,
        "related": related,
        "notes": notes.strip(),
        "update_baseline": (previous or {}).get("update_baseline"),
        "last_draft": (previous or {}).get("last_draft"),
    }


def saved_identity(db, project):
    row = db.execute(
        "select entry from project_workspaces where project=?", (project,)
    ).fetchone()
    return row["entry"] if row else None


def weekly_draft(review, records, size):
    if review["issue"]:
        raise ValueError(review["issue"])
    if any(note["availability"] != "cached" for note in review["related"]):
        raise ValueError(
            "Review and recapture the changed or unavailable project sources before drafting."
        )
    statements = {}
    sections = {"Context": [], "Discussion": [], "Next step": []}

    def body():
        lines = ["# Internal brief"]
        for section, entries in sections.items():
            lines.extend(
                [
                    f"## {section}",
                    *(entries or ["Confirm what should be included in this section."]),
                ]
            )
        return "\n\n".join(lines)

    def add_group(section, facts):
        added = []
        for identity, phrase in facts:
            if identity not in records or not phrase:
                continue
            phrase = " ".join(phrase.split())
            cited = f"{phrase} [[{identity}]]"
            if all(cited not in entries for entries in sections.values()):
                added.append((identity, phrase))
                sections[section].append(cited)
        if len(body().encode()) > size:
            if added:
                del sections[section][-len(added) :]
            return False
        for identity, phrase in added:
            if phrase not in statements.setdefault(identity, []):
                statements[identity].append(phrase)
        return True

    def add(section, identity, phrase):
        return add_group(section, [(identity, phrase)])

    conflicting = [row for row in review["milestones"] if row["conflict"]]
    for item in conflicting:
        if not add_group(
            "Discussion",
            [
                (
                    source["id"],
                    f"The {source['role'].lower()} date for {item['title']} is {source['entry_date']}.",
                )
                for source in item["sources"]
                if source["entry_date"]
            ],
        ):
            raise ValueError(
                "The competing milestone dates do not fit the configured brief length. Review them in Projects."
            )
    changed = {
        row["id"]
        for row in review["changes"]
        if row["kind"] != "No longer available in the cache"
    }
    tasks = sorted(
        review["tasks"],
        key=lambda item: (item["id"] not in changed, item["status"] != "Blocked"),
    )
    for task in tasks[:4]:
        identity, title = task["id"], task["title"]
        if task["recorded_status"]:
            add(
                "Context",
                identity,
                f"The recorded status for {title} is {task['recorded_status'].lower()}.",
            )
        if task["owner"] and len(sections["Next step"]) < 4:
            add(
                "Next step",
                identity,
                f"The recorded owner for {title} is {task['owner']}.",
            )
        if task["due"] and _date(task["due"]) and len(sections["Next step"]) < 4:
            add(
                "Next step",
                identity,
                f"The tracker date for {title} is {_date(task['due'])}.",
            )
        if task["status"] == "Blocked":
            if task["waiting"]:
                add(
                    "Discussion",
                    identity,
                    f"The tracker says {title} is waiting on {task['waiting'].rstrip('.')}.",
                )
            for dep in task["dependencies"][:2]:
                if dep["status"] and dep["status"].casefold() not in DONE:
                    add_group(
                        "Discussion",
                        [
                            (
                                identity,
                                f"The tracker lists {dep['title']} as a dependency of {title}.",
                            ),
                            (
                                dep["id"],
                                f"The recorded status for {dep['title']} is {dep['status'].lower()}.",
                            ),
                        ],
                    )
            for explanation in task.get("explanations", [])[:1]:
                add("Discussion", explanation["id"], explanation["excerpt"])
    if not statements:
        raise ValueError(
            "The cached tracker records do not contain enough project evidence for an update."
        )
    pack = [
        {
            **records[identity],
            "body": "\n\n".join(facts),
            "source_digest": digest(records[identity]["body"]),
        }
        for identity, facts in statements.items()
    ]
    return body(), pack
