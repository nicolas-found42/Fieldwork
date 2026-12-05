"""Bounded snapshots for the local desktop shell."""

import json

from vault import digest

NOTE_FIELDS = (
    "id",
    "folder",
    "kind",
    "title",
    "source",
    "note_path",
    "account",
    "accounts",
    "org",
    "person",
    "email",
    "version",
    "identity_review",
    "authority",
)
JOB_FIELDS = (
    "id",
    "kind",
    "account",
    "stage",
    "created",
    "title",
    "destination",
    "priority",
    "revision",
    "snoozed_until",
)


def fields(row, names):
    return {name: row[name] for name in names if name in row}


def note_card(note):
    return {
        **fields(note, NOTE_FIELDS),
        **{name: note[name] for name in ("note_kind", "modified_at") if note.get(name)},
        "title": (note.get("title") or "")[:300],
        "body": (note.get("body") or "")[:220],
    }


def job_preview(job):
    return {
        **fields(job, JOB_FIELDS),
        "title": job["title"][:300],
        "preview": (
            job.get("task_prompt") or job.get("prompt") or job.get("body") or ""
        )[:150],
        "change_count": len(job["changes"]),
        "warning_count": len(job.get("warnings") or ()),
        "source_names": sorted(
            {note["source"] for note in job.get("pack", ()) if note.get("source")}
        ),
        "review_key": digest(json.dumps(job["changes"], ensure_ascii=False)),
        "output": fields(job["output"], ("delivery_issue",)),
    }


def search_preview(response):
    if not response or "sources" not in response:
        return response
    return {**response, "sources": [note_card(note) for note in response["sources"]]}


def delivery_preview(row):
    return {
        **row,
        "payload": fields(row["payload"], ("title", "mode")),
        "has_content": any(
            row["payload"].get(field)
            for field in ("body", "note", "tasks", "to", "subject")
        ),
    }


def source_status(row):
    return {key: value for key, value in row.items() if key != "cursor"}
