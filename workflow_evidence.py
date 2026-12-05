"""Captured evidence for independently saved workspace records."""

from cloud_google_sources import DRIVE_CONTENT_UNAVAILABLE
from vault import digest


def source_records(vault, db):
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
